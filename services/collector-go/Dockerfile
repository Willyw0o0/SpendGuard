# Two stages: compile in the Go image, then copy one static binary into a
# minimal image with no shell. Smaller image, fewer things to patch.
FROM golang:1.23.4-alpine3.20 AS build
WORKDIR /src
# Download modules first so this layer is cached when only code changes.
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
# CGO off gives a static binary that runs without libc.
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /collector .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /collector /collector
USER nonroot
EXPOSE 9105
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD ["/collector", "healthcheck"]
ENTRYPOINT ["/collector"]
