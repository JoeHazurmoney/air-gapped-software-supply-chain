// Renovate's own settings for the DMZ (P1-F1-S10, #203). Seed copy: lab/playbooks/gitlab_seed.yml puts it
// at the root of supply-chain/renovate once. After that, change it by merge request there.
//
// This file says where Renovate runs and as whom. What it edits is in the catalog's renovate.json.
// The token is not here. The job gets it as RENOVATE_TOKEN, a masked and protected CI variable
// that lab/playbooks/renovate_bot.yml keeps up to date.
module.exports = {
  platform: "gitlab",
  // The DMZ GitLab's API, as the runner sees it: https://dmz-git01.../api/v4
  endpoint: process.env.CI_API_V4_URL,
  // Only the catalog. Renovate never looks for other projects.
  repositories: ["supply-chain/catalog"],
  // A catalog without renovate.json is left alone. Renovate does not open an onboarding request.
  onboarding: false,
  requireConfig: "required",
  // Its own commits. The finish-bumps job commits as catalog-finisher, which renovate.json ignores.
  gitAuthor: "renovate-bot <renovate-bot@lab.invalid>",
  // Renovate may not run any command from a repository's config.
  allowedCommands: [],
};
