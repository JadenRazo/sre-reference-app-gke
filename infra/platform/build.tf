# ---------------------------------------------------------------------------
# Image builds run in Cloud Build, not on a laptop. The build gets its own
# identity that can do three things: read the uploaded source, write logs,
# and push to this one image repository. `make image` names it explicitly.
# ---------------------------------------------------------------------------

resource "google_service_account" "build" {
  account_id   = "${var.name}-build"
  display_name = "Cloud Build for ${var.name}"

  depends_on = [google_project_service.apis]
}

# `gcloud builds submit` uploads the source here first. Objects expire after a
# week; the bucket is emptied and removed with the rest of the lab.
resource "google_storage_bucket" "build_source" {
  name                        = "${var.project_id}-build-source"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "build_reads_source" {
  bucket = google_storage_bucket.build_source.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.build.member
}

resource "google_project_iam_member" "build_writes_logs" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.build.member
}

resource "google_artifact_registry_repository_iam_member" "build_push" {
  repository = google_artifact_registry_repository.app.name
  location   = google_artifact_registry_repository.app.location
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.build.member
}
