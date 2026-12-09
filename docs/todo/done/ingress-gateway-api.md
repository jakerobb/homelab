# Ingress (Gateway API)

**Done** — decided and deployed 2026-09-13, using Gateway API (Cilium's built-in implementation) instead of a separate
ingress-nginx-style controller; see
[`../../../talos/README.md`](../../../talos/README.md#ingress-gateway-api-decided-and-deployed-2026-09-13). TLS decided too:
cert-manager + Let's Encrypt DNS-01 against Cloudflare, real publicly-trusted wildcard cert for `*.jakerobb.org`, plus
`external-dns`
auto-creating DNS records — see [`../../../argocd/README.md`](../../../argocd/README.md#dns--tls-decided-2026-09-13). First real
`HTTPRoute` is ArgoCD's own UI (`argocd.jakerobb.org`).
