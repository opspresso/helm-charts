{{- define "app.service-monitor" -}}
{{- if and ( .Capabilities.APIVersions.Has "monitoring.coreos.com/v1" ) ( .Values.serviceMonitor.enabled ) }}
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: {{ include "app.fullname" . }}
  namespace: {{ include "app.namespace" . }}
  labels:
    {{- include "app.labels" . | nindent 4 }}
    {{- with .Values.serviceMonitor.labels }}
    {{- toYaml . | nindent 4 }}
    {{- end }}
spec:
  endpoints:
    {{- toYaml .Values.serviceMonitor.endpoints | nindent 4 }}
  selector:
    matchLabels:
      {{- include "app.selectorLabels" . | nindent 6 }}
    {{- /* A StatefulSet's headless Service has the same labels and port; selecting it too scrapes every Pod twice. */}}
    matchExpressions:
      - key: app.kubernetes.io/component
        operator: NotIn
        values: [headless]
{{- end }}

{{- end -}}
