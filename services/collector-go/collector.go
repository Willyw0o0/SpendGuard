package main

// collector.go turns database state into Prometheus metrics.
//
// It implements prometheus.Collector, so the queries run on each scrape
// (pull model, the same design as the official postgres_exporter). Values that
// only go up in the database, like total rows loaded, are exported as counters.
// Prometheus handles a counter that resets, for example after `make reset`.

import (
	"context"
	"log/slog"
	"time"

	"github.com/prometheus/client_golang/prometheus"
)

const namespace = "spendguard"

var (
	upDesc = prometheus.NewDesc(namespace+"_collector_up",
		"1 if the collector could read the database on this scrape, else 0.",
		[]string{"database"}, nil)
	scrapeDurationDesc = prometheus.NewDesc(namespace+"_collector_scrape_duration_seconds",
		"Time spent reading both databases on this scrape.", nil, nil)
	lagDesc = prometheus.NewDesc(namespace+"_pipeline_lag_seconds",
		"Age of the oldest app change not yet loaded to the warehouse. 0 when nothing is pending.",
		[]string{"table"}, nil)
	pendingDesc = prometheus.NewDesc(namespace+"_pipeline_pending_rows",
		"App rows changed after the warehouse watermark.",
		[]string{"table"}, nil)
	freshnessDesc = prometheus.NewDesc(namespace+"_data_freshness_seconds",
		"Seconds since the last successful load of the table into the warehouse.",
		[]string{"table"}, nil)
	rowsLoadedDesc = prometheus.NewDesc(namespace+"_loader_rows_loaded_total",
		"Rows written to the warehouse by successful loads.",
		[]string{"table"}, nil)
	loadRunsDesc = prometheus.NewDesc(namespace+"_loader_runs_total",
		"Loader runs by table and outcome.",
		[]string{"table", "status"}, nil)
	failuresDesc = prometheus.NewDesc(namespace+"_pipeline_failures_total",
		"Pipeline failures: failed loader runs and failed Airflow tasks.",
		[]string{"component", "name"}, nil)
	reviewPendingDesc = prometheus.NewDesc(namespace+"_review_queue_pending",
		"Transactions waiting for an analyst decision.", nil, nil)
	reviewOldestDesc = prometheus.NewDesc(namespace+"_review_queue_oldest_seconds",
		"Age of the oldest pending review. 0 when the queue is empty.", nil, nil)
)

// PipelineCollector reads a Store on every scrape.
type PipelineCollector struct {
	store   Store
	timeout time.Duration
	log     *slog.Logger
	now     func() time.Time // swapped in tests for a fixed clock
}

func NewPipelineCollector(store Store, timeout time.Duration, log *slog.Logger) *PipelineCollector {
	return &PipelineCollector{store: store, timeout: timeout, log: log, now: time.Now}
}

func (c *PipelineCollector) Describe(ch chan<- *prometheus.Desc) {
	for _, d := range []*prometheus.Desc{
		upDesc, scrapeDurationDesc, lagDesc, pendingDesc, freshnessDesc,
		rowsLoadedDesc, loadRunsDesc, failuresDesc, reviewPendingDesc, reviewOldestDesc,
	} {
		ch <- d
	}
}

func (c *PipelineCollector) Collect(ch chan<- prometheus.Metric) {
	start := c.now()
	ctx, cancel := context.WithTimeout(context.Background(), c.timeout)
	defer cancel()

	// The warehouse goes first because the lag query needs its watermarks.
	wh, err := c.store.Warehouse(ctx)
	if err != nil {
		c.log.Error("warehouse read failed", "error", err)
		ch <- prometheus.MustNewConstMetric(upDesc, prometheus.GaugeValue, 0, "warehouse")
	} else {
		ch <- prometheus.MustNewConstMetric(upDesc, prometheus.GaugeValue, 1, "warehouse")
		c.collectWarehouse(ch, wh, start)
	}

	app, err := c.store.App(ctx, wh.Watermarks)
	if err != nil {
		c.log.Error("app read failed", "error", err)
		ch <- prometheus.MustNewConstMetric(upDesc, prometheus.GaugeValue, 0, "app")
	} else {
		ch <- prometheus.MustNewConstMetric(upDesc, prometheus.GaugeValue, 1, "app")
		c.collectApp(ch, app)
	}

	elapsed := c.now().Sub(start).Seconds()
	ch <- prometheus.MustNewConstMetric(scrapeDurationDesc, prometheus.GaugeValue, elapsed)
	c.log.Debug("scrape done", "seconds", elapsed)
}

func (c *PipelineCollector) collectWarehouse(ch chan<- prometheus.Metric, wh WarehouseState, now time.Time) {
	rows := map[string]int64{}
	for _, ls := range wh.LoadStats {
		ch <- prometheus.MustNewConstMetric(loadRunsDesc, prometheus.CounterValue,
			float64(ls.Runs), ls.Table, ls.Status)
		if ls.Status == "success" {
			rows[ls.Table] += ls.RowsLoaded
		}
		if ls.Status == "failed" {
			ch <- prometheus.MustNewConstMetric(failuresDesc, prometheus.CounterValue,
				float64(ls.Runs), "loader", ls.Table)
		}
	}
	for table, n := range rows {
		ch <- prometheus.MustNewConstMetric(rowsLoadedDesc, prometheus.CounterValue, float64(n), table)
	}
	for table, finished := range wh.LastSuccess {
		age := now.Sub(finished).Seconds()
		if age < 0 {
			age = 0 // clock skew between the database and the collector
		}
		ch <- prometheus.MustNewConstMetric(freshnessDesc, prometheus.GaugeValue, age, table)
	}
	for dag, n := range wh.DagFailures {
		ch <- prometheus.MustNewConstMetric(failuresDesc, prometheus.CounterValue, float64(n), "airflow", dag)
	}
}

func (c *PipelineCollector) collectApp(ch chan<- prometheus.Metric, app AppState) {
	for _, l := range app.Lags {
		ch <- prometheus.MustNewConstMetric(lagDesc, prometheus.GaugeValue, l.LagSeconds, l.Table)
		ch <- prometheus.MustNewConstMetric(pendingDesc, prometheus.GaugeValue, float64(l.PendingRows), l.Table)
	}
	ch <- prometheus.MustNewConstMetric(reviewPendingDesc, prometheus.GaugeValue, float64(app.ReviewPending))
	ch <- prometheus.MustNewConstMetric(reviewOldestDesc, prometheus.GaugeValue, app.ReviewOldestSeconds)
}
