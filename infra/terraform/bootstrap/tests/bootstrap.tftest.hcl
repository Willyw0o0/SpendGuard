# Mocked AWS: nothing is created. Checks that each deploy role is locked to
# its own GitHub environment and its own resources.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" }
  }
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::spendguard-tfstate-123456789012" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
}

variables {
  github_repository = "example/spendguard"
}

run "deploy_roles_are_scoped" {
  command = apply

  assert {
    condition     = jsondecode(aws_iam_role.deploy["prod"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example/spendguard:environment:prod"
    error_message = "only the prod GitHub environment may assume the prod role"
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy["prod"].policy).Statement :
      alltrue([for r in flatten([s.Resource]) : !strcontains(r, "spendguard-dev") && !strcontains(r, "spendguard/dev/")])
    ])
    error_message = "the prod role must not reach dev resources"
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy["dev"].policy).Statement :
      s.Resource == "*" ? (can(s.Condition) || alltrue([for a in s.Action : can(regex(":(Describe|Get|List)", a))])) : true
    ])
    error_message = "actions on every resource must be read only, or limited by a condition"
  }
  assert {
    condition     = aws_s3_bucket.state.bucket == "spendguard-tfstate-123456789012"
    error_message = "state bucket name includes the account id"
  }
}

run "rejects_bad_repository_name" {
  command = plan
  variables {
    github_repository = "not a repo"
  }
  expect_failures = [var.github_repository]
}
