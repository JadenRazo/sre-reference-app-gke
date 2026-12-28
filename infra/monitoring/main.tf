# ---------------------------------------------------------------------------
# What is measured (the SLI)
#
# Every request that passes through the Gateway's load balancer is counted by
# Google in the metric loadbalancing.googleapis.com/https/request_count, with
# a label for the response class (200, 300, 400, 500). Measuring at the load
# balancer sees what users see, including failures where no pod answered.
# ---------------------------------------------------------------------------

locals {
  lb_requests = join(" ", compact([
    "metric.type=\"loadbalancing.googleapis.com/https/request_count\"",
    "resource.type=\"https_lb_rule\"",
    var.url_map_name == "" ? "" : "resource.label.\"url_map_name\"=\"${var.url_map_name}\"",
  ]))

  lb_server_errors = "${local.lb_requests} metric.label.\"response_code_class\"=\"500\""

  runbook = "https://github.com/JadenRazo/sre-reference-app-gke/blob/main/docs/RUNBOOK.md"
}

resource "google_monitoring_custom_service" "app" {
  service_id   = var.name
  display_name = var.name
}

# ---------------------------------------------------------------------------
# The objective (the SLO): 99% of requests succeed over a rolling 30 days.
# "Succeed" means the response was not a 5xx.
# ---------------------------------------------------------------------------

resource "google_monitoring_slo" "availability" {
  service      = google_monitoring_custom_service.app.service_id
  slo_id       = "availability-99"
  display_name = "99% of requests succeed (rolling 30 days)"

  goal                = var.slo_goal
  rolling_period_days = 30

  request_based_sli {
    good_total_ratio {
      total_service_filter = local.lb_requests
      bad_service_filter   = local.lb_server_errors
    }
  }
}

# ---------------------------------------------------------------------------
# Alerts on how fast the error budget is being spent (burn rate).
# Thresholds and windows follow the Google SRE Workbook, chapter 5, table 5-1.
# ---------------------------------------------------------------------------

resource "google_monitoring_notification_channel" "email" {
  display_name = "${var.name} on-call email"
  type         = "email"

  labels = {
    email_address = var.alert_email
  }
}

resource "google_monitoring_alert_policy" "fast_burn" {
  display_name = "${var.name} fast burn (1h window, 14.4x)"
  combiner     = "OR"
  severity     = "CRITICAL"

  conditions {
    display_name = "Error budget burn rate over 1 hour is above 14.4"

    condition_threshold {
      filter          = "select_slo_burn_rate(\"${google_monitoring_slo.availability.name}\", \"60m\")"
      comparison      = "COMPARISON_GT"
      threshold_value = 14.4
      duration        = "0s"
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]

  documentation {
    mime_type = "text/markdown"
    content   = "Page. At this rate the 30-day error budget is gone in about 2 days. Start with the runbook: ${local.runbook}"
  }
}

resource "google_monitoring_alert_policy" "slow_burn" {
  display_name = "${var.name} slow burn (6h window, 6x)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Error budget burn rate over 6 hours is above 6"

    condition_threshold {
      filter          = "select_slo_burn_rate(\"${google_monitoring_slo.availability.name}\", \"360m\")"
      comparison      = "COMPARISON_GT"
      threshold_value = 6
      duration        = "0s"
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]

  documentation {
    mime_type = "text/markdown"
    content   = "Ticket. At this rate the 30-day error budget is gone in about 5 days. Runbook: ${local.runbook}"
  }
}
