variable "project_id" {
  description = "Same project as infra/platform."
  type        = string
}

variable "name" {
  description = "Prefix for resource names."
  type        = string
  default     = "sre-app"
}

variable "alert_email" {
  description = "Where burn-rate alerts are sent."
  type        = string
}

variable "url_map_name" {
  description = "URL map of the Gateway's load balancer (gcloud compute url-maps list). Empty means every external Application Load Balancer in the project, which is fine while this is the only one."
  type        = string
  default     = ""
}

variable "slo_goal" {
  description = "Target share of requests that must succeed."
  type        = number
  default     = 0.99
}
