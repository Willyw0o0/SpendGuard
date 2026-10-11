package main

import (
	"context"
	"os"
	"testing"
	"time"
)

// TestPostgresStore runs the real queries against the demo databases.
// It needs `make demo` first and is skipped unless COLLECTOR_TEST_DB=1:
//
//	COLLECTOR_TEST_DB=1 POSTGRES_PASSWORD=... go test ./...
func TestPostgresStore(t *testing.T) {
	if os.Getenv("COLLECTOR_TEST_DB") != "1" {
		t.Skip("set COLLECTOR_TEST_DB=1 to run against Postgres")
	}
	cfg, err := loadConfig(os.Getenv)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	store, err := NewPostgresStore(ctx, cfg.AppDSN, cfg.WarehouseDSN)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	wh, err := store.Warehouse(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if len(wh.Watermarks) != len(SourceTables) {
		t.Fatalf("watermarks for %d tables, want %d (run make demo)", len(wh.Watermarks), len(SourceTables))
	}
	var loaded int64
	for _, ls := range wh.LoadStats {
		if ls.Status == "success" {
			loaded += ls.RowsLoaded
		}
	}
	if loaded == 0 {
		t.Fatal("no rows loaded according to raw._load_runs")
	}

	app, err := store.App(ctx, wh.Watermarks)
	if err != nil {
		t.Fatal(err)
	}
	if len(app.Lags) != len(SourceTables) {
		t.Fatalf("lag rows = %d", len(app.Lags))
	}
	for _, l := range app.Lags {
		if l.PendingRows < 0 || l.LagSeconds < 0 || (l.PendingRows == 0 && l.LagSeconds != 0) {
			t.Errorf("bad lag %+v", l)
		}
	}
	if app.ReviewPending > 0 && app.ReviewOldestSeconds <= 0 {
		t.Errorf("pending reviews but oldest age is %v", app.ReviewOldestSeconds)
	}
}
