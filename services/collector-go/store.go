package main

// store.go reads pipeline state from the two Postgres databases.
//
// The collector never keeps its own state. Every scrape asks the databases,
// so a restart loses nothing and the numbers always match the source of truth
// (raw._load_runs and raw._load_watermarks written by the loader,
// ops.pipeline_alerts written by Airflow, and the app tables).

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// SourceTables are the app tables the loader copies, in load order.
var SourceTables = []string{"users", "cards", "merchants", "transactions", "fraud_labels"}

// TableLag says how far the warehouse is behind one app table.
type TableLag struct {
	Table       string
	PendingRows int64   // app rows changed after the warehouse watermark
	LagSeconds  float64 // age of the oldest pending change, 0 when nothing is pending
}

// LoadStats summarizes raw._load_runs for one table and status.
type LoadStats struct {
	Table      string
	Status     string // success or failed
	Runs       int64
	RowsLoaded int64
}

// WarehouseState is everything the collector reads from the warehouse.
type WarehouseState struct {
	Watermarks  map[string]time.Time // table -> newest updated_at loaded
	LoadStats   []LoadStats
	LastSuccess map[string]time.Time // table -> finish time of last good load
	DagFailures map[string]int64     // dag_id -> failed task count
}

// AppState is everything the collector reads from the app database.
type AppState struct {
	Lags                []TableLag
	ReviewPending       int64
	ReviewOldestSeconds float64
}

// Store is the interface the collector depends on. Tests pass a fake.
type Store interface {
	Warehouse(ctx context.Context) (WarehouseState, error)
	App(ctx context.Context, watermarks map[string]time.Time) (AppState, error)
}

// PostgresStore reads both databases through connection pools.
type PostgresStore struct {
	app *pgxpool.Pool
	wh  *pgxpool.Pool
}

func NewPostgresStore(ctx context.Context, appDSN, whDSN string) (*PostgresStore, error) {
	app, err := pgxpool.New(ctx, appDSN)
	if err != nil {
		return nil, fmt.Errorf("app pool: %w", err)
	}
	wh, err := pgxpool.New(ctx, whDSN)
	if err != nil {
		app.Close()
		return nil, fmt.Errorf("warehouse pool: %w", err)
	}
	return &PostgresStore{app: app, wh: wh}, nil
}

func (s *PostgresStore) Close() {
	s.app.Close()
	s.wh.Close()
}

// tableExists lets the collector run before the first load or the first alert,
// when the bookkeeping tables do not exist yet.
func tableExists(ctx context.Context, q pgx.Tx, name string) (bool, error) {
	var found *string
	err := q.QueryRow(ctx, "SELECT to_regclass($1)::text", name).Scan(&found)
	return found != nil, err
}

func (s *PostgresStore) Warehouse(ctx context.Context) (WarehouseState, error) {
	state := WarehouseState{
		Watermarks:  map[string]time.Time{},
		LastSuccess: map[string]time.Time{},
		DagFailures: map[string]int64{},
	}
	// A read only transaction: the collector must never change data.
	tx, err := s.wh.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return state, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck // read only, nothing to keep

	if ok, err := tableExists(ctx, tx, "raw._load_watermarks"); err != nil {
		return state, err
	} else if ok {
		// pgx also reports a Query error through ForEachRow, so one check covers both.
		rows, _ := tx.Query(ctx, "SELECT table_name, high_watermark FROM raw._load_watermarks")
		var table string
		var wm time.Time
		_, err := pgx.ForEachRow(rows, []any{&table, &wm}, func() error {
			state.Watermarks[table] = wm
			return nil
		})
		if err != nil {
			return state, fmt.Errorf("watermarks: %w", err)
		}
	}

	if ok, err := tableExists(ctx, tx, "raw._load_runs"); err != nil {
		return state, err
	} else if ok {
		rows, _ := tx.Query(ctx, `
			SELECT table_name, status, count(*), coalesce(sum(rows_loaded), 0)
			FROM raw._load_runs GROUP BY table_name, status`)
		var ls LoadStats
		_, err := pgx.ForEachRow(rows, []any{&ls.Table, &ls.Status, &ls.Runs, &ls.RowsLoaded}, func() error {
			state.LoadStats = append(state.LoadStats, ls)
			return nil
		})
		if err != nil {
			return state, fmt.Errorf("load runs: %w", err)
		}

		rows, _ = tx.Query(ctx, `
			SELECT table_name, max(finished_at)
			FROM raw._load_runs WHERE status = 'success' GROUP BY table_name`)
		var table string
		var finished time.Time
		_, err = pgx.ForEachRow(rows, []any{&table, &finished}, func() error {
			state.LastSuccess[table] = finished
			return nil
		})
		if err != nil {
			return state, fmt.Errorf("last success: %w", err)
		}
	}

	if ok, err := tableExists(ctx, tx, "ops.pipeline_alerts"); err != nil {
		return state, err
	} else if ok {
		rows, _ := tx.Query(ctx, "SELECT dag_id, count(*) FROM ops.pipeline_alerts GROUP BY dag_id")
		var dag string
		var n int64
		_, err := pgx.ForEachRow(rows, []any{&dag, &n}, func() error {
			state.DagFailures[dag] = n
			return nil
		})
		if err != nil {
			return state, fmt.Errorf("pipeline alerts: %w", err)
		}
	}
	return state, nil
}

func (s *PostgresStore) App(ctx context.Context, watermarks map[string]time.Time) (AppState, error) {
	var state AppState
	tx, err := s.app.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return state, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck // read only, nothing to keep

	for _, table := range SourceTables {
		// No watermark yet means nothing was loaded, so every row is pending.
		low, ok := watermarks[table]
		if !ok {
			low = time.Unix(0, 0)
		}
		lag := TableLag{Table: table}
		// table comes from the fixed SourceTables list, never from input.
		sql := fmt.Sprintf(`
			SELECT count(*), coalesce(extract(epoch FROM now() - min(updated_at)), 0)::float8
			FROM %s WHERE updated_at > $1`, table)
		if err := tx.QueryRow(ctx, sql, low).Scan(&lag.PendingRows, &lag.LagSeconds); err != nil {
			return state, fmt.Errorf("lag for %s: %w", table, err)
		}
		state.Lags = append(state.Lags, lag)
	}

	err = tx.QueryRow(ctx, `
		SELECT count(*), coalesce(extract(epoch FROM now() - min(queued_at)), 0)::float8
		FROM transactions WHERE review_status = 'pending'`,
	).Scan(&state.ReviewPending, &state.ReviewOldestSeconds)
	if err != nil {
		return state, fmt.Errorf("review queue: %w", err)
	}
	return state, nil
}
