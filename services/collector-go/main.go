// Command collector is a Prometheus exporter for SpendGuard pipeline health.
//
// It serves:
//
//	/metrics  pipeline lag, rows loaded, failures, freshness, review queue
//	/healthz  liveness for Docker health checks
//
// Configuration comes from environment variables (see loadConfig).
// Logs are JSON lines on stdout, one per event, with a request_id per HTTP call.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

type Config struct {
	ListenAddr    string
	AppDSN        string
	WarehouseDSN  string
	ScrapeTimeout time.Duration
	LogLevel      slog.Level
}

// loadConfig reads settings from env. getenv is a parameter so tests can pass a map.
func loadConfig(getenv func(string) string) (Config, error) {
	get := func(key, def string) string {
		if v := getenv(key); v != "" {
			return v
		}
		return def
	}
	password := getenv("POSTGRES_PASSWORD")
	if password == "" {
		return Config{}, errors.New("POSTGRES_PASSWORD is required")
	}
	dsn := func(db string) string {
		return fmt.Sprintf("host=%s port=%s dbname=%s user=%s password=%s",
			get("POSTGRES_HOST", "localhost"), get("POSTGRES_PORT", "5432"), db,
			get("POSTGRES_USER", "spendguard"), password)
	}
	timeout, err := strconv.Atoi(get("COLLECTOR_SCRAPE_TIMEOUT_SECONDS", "5"))
	if err != nil || timeout <= 0 {
		return Config{}, fmt.Errorf("COLLECTOR_SCRAPE_TIMEOUT_SECONDS must be a positive integer")
	}
	var level slog.Level
	if err := level.UnmarshalText([]byte(get("LOG_LEVEL", "INFO"))); err != nil {
		return Config{}, fmt.Errorf("LOG_LEVEL: %w", err)
	}
	return Config{
		ListenAddr:    ":" + get("COLLECTOR_PORT", "9105"),
		AppDSN:        dsn(get("APP_DB", "spendguard_app")),
		WarehouseDSN:  dsn(get("WAREHOUSE_DB", "spendguard_wh")),
		ScrapeTimeout: time.Duration(timeout) * time.Second,
		LogLevel:      level,
	}, nil
}

func newRequestID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// withRequestLog gives every request an id (or keeps the caller's X-Request-ID)
// and writes one JSON access log line when it finishes.
func withRequestLog(log *slog.Logger, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id := r.Header.Get("X-Request-ID")
		if id == "" {
			id = newRequestID()
		}
		w.Header().Set("X-Request-ID", id)
		start := time.Now()
		next.ServeHTTP(w, r)
		log.Info("request", "request_id", id, "method", r.Method, "path", r.URL.Path,
			"duration_ms", time.Since(start).Milliseconds())
	})
}

// newMux builds the HTTP routes. Split out so tests can call it with a fake store.
func newMux(reg *prometheus.Registry, log *slog.Logger) http.Handler {
	mux := http.NewServeMux()
	mux.Handle("/metrics", promhttp.HandlerFor(reg, promhttp.HandlerOpts{}))
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok\n"))
	})
	return withRequestLog(log, mux)
}

// healthcheck is used by the Docker HEALTHCHECK. The image has no shell or curl,
// so the binary checks itself: `collector healthcheck`.
func healthcheck(port string) int {
	client := http.Client{Timeout: 2 * time.Second}
	resp, err := client.Get("http://127.0.0.1:" + port + "/healthz")
	if err != nil {
		return 1
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "healthcheck" {
		port := os.Getenv("COLLECTOR_PORT")
		if port == "" {
			port = "9105"
		}
		os.Exit(healthcheck(port))
	}

	cfg, err := loadConfig(os.Getenv)
	log := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: cfg.LogLevel})).
		With("service", "collector")
	if err != nil {
		log.Error("bad config", "error", err)
		os.Exit(1)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	store, err := NewPostgresStore(ctx, cfg.AppDSN, cfg.WarehouseDSN)
	if err != nil {
		log.Error("database setup failed", "error", err)
		os.Exit(1)
	}
	defer store.Close()

	// A private registry holds only our metrics plus Go runtime and process
	// metrics, which help spot leaks in the collector itself.
	reg := prometheus.NewRegistry()
	reg.MustRegister(
		NewPipelineCollector(store, cfg.ScrapeTimeout, log),
		collectors.NewGoCollector(),
		collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}),
	)

	srv := &http.Server{Addr: cfg.ListenAddr, Handler: newMux(reg, log), ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutdown)
	}()
	log.Info("listening", "addr", cfg.ListenAddr)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Error("server failed", "error", err)
		os.Exit(1)
	}
	log.Info("stopped")
}
