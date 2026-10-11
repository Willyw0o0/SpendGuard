package main

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/testutil"
)

// fakeStore returns fixed state, or an error, without a database.
type fakeStore struct {
	wh       WarehouseState
	app      AppState
	whErr    error
	appErr   error
	gotMarks map[string]time.Time // watermarks the collector passed to App
}

func (f *fakeStore) Warehouse(context.Context) (WarehouseState, error) { return f.wh, f.whErr }

func (f *fakeStore) App(_ context.Context, marks map[string]time.Time) (AppState, error) {
	f.gotMarks = marks
	return f.app, f.appErr
}

var fixedNow = time.Date(2026, 12, 1, 12, 0, 0, 0, time.UTC)

func quietLog() *slog.Logger { return slog.New(slog.NewJSONHandler(io.Discard, nil)) }

func newTestCollector(store Store) *PipelineCollector {
	c := NewPipelineCollector(store, time.Second, quietLog())
	c.now = func() time.Time { return fixedNow }
	return c
}

func healthyStore() *fakeStore {
	return &fakeStore{
		wh: WarehouseState{
			Watermarks: map[string]time.Time{"transactions": fixedNow.Add(-time.Minute)},
			LoadStats: []LoadStats{
				{Table: "transactions", Status: "success", Runs: 4, RowsLoaded: 2000},
				{Table: "transactions", Status: "failed", Runs: 1},
				{Table: "users", Status: "success", Runs: 2, RowsLoaded: 500},
			},
			LastSuccess: map[string]time.Time{
				"transactions": fixedNow.Add(-90 * time.Second),
				"users":        fixedNow.Add(-10 * time.Minute),
			},
			DagFailures: map[string]int64{"spendguard_transform": 3},
		},
		app: AppState{
			Lags: []TableLag{
				{Table: "transactions", PendingRows: 42, LagSeconds: 75},
				{Table: "users", PendingRows: 0, LagSeconds: 0},
			},
			ReviewPending:       93,
			ReviewOldestSeconds: 3600,
		},
	}
}

func TestCollectsPipelineMetrics(t *testing.T) {
	c := newTestCollector(healthyStore())
	want := `
# HELP spendguard_pipeline_lag_seconds Age of the oldest app change not yet loaded to the warehouse. 0 when nothing is pending.
# TYPE spendguard_pipeline_lag_seconds gauge
spendguard_pipeline_lag_seconds{table="transactions"} 75
spendguard_pipeline_lag_seconds{table="users"} 0
# HELP spendguard_pipeline_pending_rows App rows changed after the warehouse watermark.
# TYPE spendguard_pipeline_pending_rows gauge
spendguard_pipeline_pending_rows{table="transactions"} 42
spendguard_pipeline_pending_rows{table="users"} 0
# HELP spendguard_loader_rows_loaded_total Rows written to the warehouse by successful loads.
# TYPE spendguard_loader_rows_loaded_total counter
spendguard_loader_rows_loaded_total{table="transactions"} 2000
spendguard_loader_rows_loaded_total{table="users"} 500
# HELP spendguard_data_freshness_seconds Seconds since the last successful load of the table into the warehouse.
# TYPE spendguard_data_freshness_seconds gauge
spendguard_data_freshness_seconds{table="transactions"} 90
spendguard_data_freshness_seconds{table="users"} 600
# HELP spendguard_review_queue_pending Transactions waiting for an analyst decision.
# TYPE spendguard_review_queue_pending gauge
spendguard_review_queue_pending 93
`
	err := testutil.CollectAndCompare(c, strings.NewReader(want),
		"spendguard_pipeline_lag_seconds", "spendguard_pipeline_pending_rows",
		"spendguard_loader_rows_loaded_total", "spendguard_data_freshness_seconds",
		"spendguard_review_queue_pending")
	if err != nil {
		t.Fatal(err)
	}
}

func TestFailuresCombineLoaderAndAirflow(t *testing.T) {
	c := newTestCollector(healthyStore())
	want := `
# HELP spendguard_pipeline_failures_total Pipeline failures: failed loader runs and failed Airflow tasks.
# TYPE spendguard_pipeline_failures_total counter
spendguard_pipeline_failures_total{component="airflow",name="spendguard_transform"} 3
spendguard_pipeline_failures_total{component="loader",name="transactions"} 1
# HELP spendguard_loader_runs_total Loader runs by table and outcome.
# TYPE spendguard_loader_runs_total counter
spendguard_loader_runs_total{status="failed",table="transactions"} 1
spendguard_loader_runs_total{status="success",table="transactions"} 4
spendguard_loader_runs_total{status="success",table="users"} 2
`
	err := testutil.CollectAndCompare(c, strings.NewReader(want),
		"spendguard_pipeline_failures_total", "spendguard_loader_runs_total")
	if err != nil {
		t.Fatal(err)
	}
}

func TestWatermarksFlowFromWarehouseToAppQuery(t *testing.T) {
	store := healthyStore()
	testutil.CollectAndCount(newTestCollector(store))
	if got := store.gotMarks["transactions"]; !got.Equal(fixedNow.Add(-time.Minute)) {
		t.Fatalf("App got watermark %v", got)
	}
}

func TestDatabaseDownSetsUpToZeroAndKeepsOtherMetrics(t *testing.T) {
	store := healthyStore()
	store.whErr = errors.New("connection refused")
	store.wh = WarehouseState{} // what a failed read returns
	c := newTestCollector(store)

	want := `
# HELP spendguard_collector_up 1 if the collector could read the database on this scrape, else 0.
# TYPE spendguard_collector_up gauge
spendguard_collector_up{database="app"} 1
spendguard_collector_up{database="warehouse"} 0
`
	if err := testutil.CollectAndCompare(c, strings.NewReader(want), "spendguard_collector_up"); err != nil {
		t.Fatal(err)
	}
	// App metrics still come through, warehouse metrics are absent, not zero.
	// Absent is honest: a zero would claim "no failures" when we do not know.
	if n := testutil.CollectAndCount(c, "spendguard_pipeline_lag_seconds"); n != 2 {
		t.Fatalf("lag series = %d, want 2", n)
	}
	if n := testutil.CollectAndCount(c, "spendguard_loader_rows_loaded_total"); n != 0 {
		t.Fatalf("rows loaded series = %d, want 0", n)
	}
}

func TestFreshnessNeverNegative(t *testing.T) {
	store := healthyStore()
	store.wh.LastSuccess = map[string]time.Time{"users": fixedNow.Add(5 * time.Second)}
	want := `
# HELP spendguard_data_freshness_seconds Seconds since the last successful load of the table into the warehouse.
# TYPE spendguard_data_freshness_seconds gauge
spendguard_data_freshness_seconds{table="users"} 0
`
	err := testutil.CollectAndCompare(newTestCollector(store), strings.NewReader(want),
		"spendguard_data_freshness_seconds")
	if err != nil {
		t.Fatal(err)
	}
}

func TestCollectorPassesLint(t *testing.T) {
	// testutil.CollectAndLint checks metric names and help text follow
	// Prometheus naming rules (for example, counters end in _total).
	problems, err := testutil.CollectAndLint(newTestCollector(healthyStore()))
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range problems {
		t.Errorf("%s: %s", p.Metric, p.Text)
	}
}

func TestHTTPEndpoints(t *testing.T) {
	reg := prometheus.NewRegistry()
	reg.MustRegister(newTestCollector(healthyStore()))
	srv := httptest.NewServer(newMux(reg, quietLog()))
	defer srv.Close()

	resp, err := http.Get(srv.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if !strings.Contains(string(body), `spendguard_review_queue_oldest_seconds 3600`) {
		t.Fatalf("metrics body missing review queue age:\n%s", body)
	}
	if resp.Header.Get("X-Request-ID") == "" {
		t.Fatal("missing X-Request-ID header")
	}

	req, _ := http.NewRequest(http.MethodGet, srv.URL+"/healthz", nil)
	req.Header.Set("X-Request-ID", "abc123")
	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK || resp.Header.Get("X-Request-ID") != "abc123" {
		t.Fatalf("healthz status=%d id=%q", resp.StatusCode, resp.Header.Get("X-Request-ID"))
	}
}

func TestLoadConfig(t *testing.T) {
	env := map[string]string{"POSTGRES_PASSWORD": "pw", "POSTGRES_HOST": "postgres"}
	cfg, err := loadConfig(func(k string) string { return env[k] })
	if err != nil {
		t.Fatal(err)
	}
	if cfg.ListenAddr != ":9105" || cfg.ScrapeTimeout != 5*time.Second {
		t.Fatalf("defaults wrong: %+v", cfg)
	}
	if !strings.Contains(cfg.AppDSN, "host=postgres") || !strings.Contains(cfg.WarehouseDSN, "dbname=spendguard_wh") {
		t.Fatalf("dsn wrong: %s / %s", cfg.AppDSN, cfg.WarehouseDSN)
	}

	if _, err := loadConfig(func(string) string { return "" }); err == nil {
		t.Fatal("missing password should fail")
	}
	env["COLLECTOR_SCRAPE_TIMEOUT_SECONDS"] = "zero"
	if _, err := loadConfig(func(k string) string { return env[k] }); err == nil {
		t.Fatal("bad timeout should fail")
	}
}
