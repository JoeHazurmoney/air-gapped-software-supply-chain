# Ansible managed
# GitLab CE on vet-git01 (vetting enclave). Read at every container start,
# which runs `gitlab-ctl reconfigure`; lab/playbooks/gitlab.yml restarts the
# container when this file changes.

external_url 'https://10.77.0.130'

# HTTPS with a certificate from the lab CA (key made on this host)
nginx['ssl_certificate'] = '/etc/gitlab/ssl/gitlab.crt'
nginx['ssl_certificate_key'] = '/etc/gitlab/ssl/gitlab.key'
nginx['redirect_http_to_https'] = true
letsencrypt['enable'] = false

# Git over SSH: the container's port 22 is published as 2222
gitlab_rails['gitlab_shell_ssh_port'] = 2222

# Used only when the database is first created
gitlab_rails['initial_root_password'] = '<redacted>'

# gitlab-backup create prunes its own tars older than 7 days
# (lab/playbooks/gitlab_backup.yml); the disk is shared with the data
gitlab_rails['backup_keep_time'] = 604800

# Air gap: nothing to phone home to
gitlab_rails['usage_ping_enabled'] = false

# Not used here: images live in Nexus (vet-store01), not GitLab's registry
registry['enable'] = false
gitlab_kas['enable'] = false

# Memory-constrained host (2 vCPUs, 6 GB, shared with the runner's jobs):
# GitLab's "running in a memory-constrained environment" settings
puma['worker_processes'] = 0
sidekiq['concurrency'] = 10
prometheus_monitoring['enable'] = false
gitlab_rails['env'] = {
  'MALLOC_CONF' => 'dirty_decay_ms:1000,muzzy_decay_ms:1000'
}
gitaly['env'] = {
  'MALLOC_CONF' => 'dirty_decay_ms:1000,muzzy_decay_ms:1000',
  'GITALY_COMMAND_SPAWN_MAX_PARALLEL' => '2'
}
