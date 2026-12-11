# One dashboard, three charts, all from load balancer metrics.
# If this resource errors on apply, the SLO and alerts above are unaffected;
# comment it out, finish the build, and fix it afterwards.

locals {
  rate_by_class = {
    alignmentPeriod    = "60s"
    perSeriesAligner   = "ALIGN_RATE"
    crossSeriesReducer = "REDUCE_SUM"
    groupByFields      = ["metric.label.response_code_class"]
  }

  rate_total = {
    alignmentPeriod    = "60s"
    perSeriesAligner   = "ALIGN_RATE"
    crossSeriesReducer = "REDUCE_SUM"
  }
}

resource "google_monitoring_dashboard" "app" {
  dashboard_json = jsonencode({
    displayName = var.name
    mosaicLayout = {
      columns = 12
      tiles = [
        {
          xPos   = 0
          yPos   = 0
          width  = 6
          height = 4
          widget = {
            title = "Requests per second by response class"
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter      = local.lb_requests
                    aggregation = local.rate_by_class
                  }
                }
              }]
            }
          }
        },
        {
          xPos   = 6
          yPos   = 0
          width  = 6
          height = 4
          widget = {
            title = "Share of requests answered with a 5xx"
            xyChart = {
              # Draws the fast-burn line on the chart, so a reader can see
              # whether the current error rate is above the alert threshold.
              thresholds = [{
                value = 14.4 * (1 - var.slo_goal)
                label = "fast-burn threshold"
              }]
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilterRatio = {
                    numerator = {
                      filter      = local.lb_server_errors
                      aggregation = local.rate_total
                    }
                    denominator = {
                      filter      = local.lb_requests
                      aggregation = local.rate_total
                    }
                  }
                }
              }]
            }
          }
        },
        {
          xPos   = 0
          yPos   = 4
          width  = 12
          height = 4
          widget = {
            title = "Backend latency, 50th and 99th percentile (ms)"
            xyChart = {
              dataSets = [
                for percentile in ["REDUCE_PERCENTILE_50", "REDUCE_PERCENTILE_99"] : {
                  plotType = "LINE"
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = replace(local.lb_requests, "https/request_count", "https/backend_latencies")
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_DELTA"
                        crossSeriesReducer = percentile
                      }
                    }
                  }
                }
              ]
            }
          }
        },
      ]
    }
  })
}
