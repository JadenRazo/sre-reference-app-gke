output "cluster_name" {
  value = google_container_cluster.this.name
}

output "region" {
  value = var.region
}

output "image_repository" {
  description = "Push images here: <image_repository>/sre-app:<tag>"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.app.repository_id}"
}

output "get_credentials_command" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.this.name} --region ${var.region} --project ${var.project_id}"
}

output "wif_provider" {
  description = "Set as the GCP_WIF_PROVIDER repository variable in GitHub."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "deployer_service_account" {
  description = "Set as the GCP_DEPLOYER_SA repository variable in GitHub."
  value       = google_service_account.deployer.email
}

output "build_service_account" {
  description = "Identity that `make image` asks Cloud Build to run as."
  value       = google_service_account.build.email
}

output "build_source_bucket" {
  description = "Where `make image` uploads the source for a build."
  value       = google_storage_bucket.build_source.name
}
