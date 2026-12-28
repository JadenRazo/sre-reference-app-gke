variable "project_id" {
  description = "GCP project that holds the lab. Use a project created only for this."
  type        = string
}

variable "region" {
  description = "Region for the cluster, subnet, and image registry."
  type        = string
  default     = "us-west1"
}

variable "name" {
  description = "Prefix for resource names."
  type        = string
  default     = "sre-app"
}

variable "github_repository" {
  description = "owner/name of the only GitHub repository allowed to deploy."
  type        = string
  default     = "JadenRazo/sre-reference-app-gke"
}

variable "wif_pool_id" {
  description = "Workload Identity Pool id. Deleted pools keep their id reserved for 30 days, so change this if you destroy and re-apply."
  type        = string
  default     = "github"
}
