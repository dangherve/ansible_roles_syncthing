# Grafana panels (Prometheus datasource)

- Availability: `up{job=~"syncthing-.*"}`
- Active connections: `syncthing_connections_active{job=~"syncthing-.*"}`
- Database updates per second: `sum by(instance) (rate(syncthing_db_files_updated_total{job=~"syncthing-.*"}[5m]))`
- Build version: `syncthing_build_info{job=~"syncthing-.*"}`

Inspect /metrics to confirm available series on your installed version. These native metrics do not promise a complete folder backlog/error or free-disk monitoring API. Use node_exporter for disk space; a REST-based exporter can be added separately for detailed folder status.
