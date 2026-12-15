output "slo_name" {
  description = "Pass to the harness as --slo-name."
  value       = google_monitoring_slo.availability.name
}

# The console addresses a service by project number, not project id. The
# service's full name is "projects/NUMBER/services/ID", so the number is taken
# from there.
output "slo_console_url" {
  value = "https://console.cloud.google.com/monitoring/services/${split("/", google_monitoring_custom_service.app.name)[1]}/${google_monitoring_custom_service.app.service_id}?project=${var.project_id}"
}

output "fast_burn_policy" {
  value = google_monitoring_alert_policy.fast_burn.name
}

output "slow_burn_policy" {
  value = google_monitoring_alert_policy.slow_burn.name
}
