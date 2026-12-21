# ─── Optional monthly budget alert ───────────────────────────────────────────
# Created only when billing_account_id is provided (requires Billing Account
# Costs Manager on the billing account for the deployer).
data "google_project" "app" {
  project_id = var.app_project_id
}

resource "google_billing_budget" "monthly" {
  count           = var.billing_account_id == "" ? 0 : 1
  billing_account = var.billing_account_id
  display_name    = "${var.service_name} monthly budget"

  budget_filter {
    projects = ["projects/${data.google_project.app.number}"]
  }

  amount {
    specified_amount {
      currency_code = "CAD"
      units         = tostring(var.monthly_budget_cad)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }
}
