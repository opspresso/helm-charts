{{- define "app.backendtlspolicy" -}}
{{- if and .Values.routing.httpRoute.enabled .Values.routing.backendTLSPolicy.enabled -}}
{{- $fullName := include "app.fullname" . -}}
{{- $policy := .Values.routing.backendTLSPolicy -}}
{{- $validation := $policy.validation | default dict -}}
{{- if not $validation.hostname -}}
{{- fail "routing.backendTLSPolicy.validation.hostname is required: the name the backend certificate must match." -}}
{{- end -}}
{{- if eq (not $validation.caCertificateRefs) (not $validation.wellKnownCACertificates) -}}
{{- fail "routing.backendTLSPolicy.validation needs caCertificateRefs or wellKnownCACertificates, not both." -}}
{{- end -}}
apiVersion: gateway.networking.k8s.io/v1
kind: BackendTLSPolicy
metadata:
  name: {{ $fullName }}
  namespace: {{ include "app.namespace" . }}
  labels:
    {{- include "app.labels" . | nindent 4 }}
  {{- with $policy.annotations }}
  annotations:
    {{- toYaml . | nindent 4 }}
  {{- end }}
spec:
  targetRefs:
    {{- if $policy.targetRefs }}
    {{- toYaml $policy.targetRefs | nindent 4 }}
    {{- else }}
    - group: ""
      kind: Service
      name: {{ $fullName }}
    {{- end }}
  validation:
    {{- toYaml $validation | nindent 4 }}
{{- end }}

{{- end -}}
