output "slo_name" {
  description = "Pass to the harness as --slo-name."
  value       = google_monitoring_slo.availability.name
}

output "slo_console_url" {
  value = "https://console.cloud.google.com/monitoring/services/${google_monitoring_custom_service.app.service_id}?project=${var.project_id}"
}

output "fast_burn_policy" {
  value = google_monitoring_alert_policy.fast_burn.name
}

output "slow_burn_policy" {
  value = google_monitoring_alert_policy.slow_burn.name
}
