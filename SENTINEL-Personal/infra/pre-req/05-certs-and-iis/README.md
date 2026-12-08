# 05 — Certificates, CyberArk CCP & Avi VIP
1. Place corporate root/intermediate CA bundle at `C:\sentinel\certs\corp-ca.pem` (and `/etc/sentinel/certs/corp-ca.pem` on Linux; use `C:\ProgramData\SENTINEL\agent\` only on agent hosts).
2. Place CyberArk CCP client cert & key (`ccp-client.pem`, `ccp-client.key`) on SENTINEL VMs and agent hosts.
3. Configure Avi VIP `:443` → SENTINEL Windows VMs `:8443` and OTel Ingest VIP `:4318`.
