# MR-01 · Inicio y auditoría de fuentes
Estado: IN_PROGRESS / datos históricos aún no certificados. Base: 90b5554d9f652ae27e5c1a7fb5ca98007ff255a6 (contratos).
Contrato rector: [MR-01](CONTRATO_MR_01_MEDIR.md).

## Confirmado por inspección de código
| Fuente | Evidencia confirmada | Limitación |
|---|---|---|
| Activos | socios_activos_parser.py y warehouse.py: ID socio, PIN, fecha ingreso/firma, último pago, vencimiento, KPI; snapshot diario canónico | No prueba que fecha ingreso sea inicio del episodio vigente; cobertura histórica desconocida |
| Activos resolver | resolve_latest_canonical_socios_activos_snapshot filtra cutoff >= mínimo y devuelve el más reciente | No sirve para resolver por sí solo un corte histórico exacto; evitar fuga temporal |
| Vencidos | socios_vencidos_parser.py, warehouse.py y docs/warehouse/socios_vencidos_cartera.md: vencimiento, último pago; IdSocio opcional; cartera con clave sucursal_key/PIN/fecha vencimiento | Episodio de vencimiento no es episodio completo de membresía; ausencia de alta; cartera mutable, última observación puede borrar ID; no usar como historia as-of sin evidencia |
| Venta Total | venta_total_parser.py, venta_total_repository.py y warehouse.py: folio, clave, producto, fecha, PIN, estatus, importe, API; snapshots canónicos | No prueba continuidad de membresía, duración del producto ni identidad estable; verificar rango y evitar solapamientos |
| Estado actual vencidos | socios_vencidos_current_status_resolver.py: señales ID, branch/PIN, teléfono y email | No importar inferencia de teléfono/email como identidad histórica; estado actual no reconstruye pasado |

## Primer entregable
Auditoría read-only: `backend/scripts/ops/track_retention_source_audit.sql`. Requiere psql y operador autorizado. Ejecutar primero en entorno de prueba con datos representativos:
```sh
psql -X -v ON_ERROR_STOP=1 -v cutoff=2026-11-30 -f backend/scripts/ops/track_retention_source_audit.sql
```
Usar conexión configurada por operador, nunca pegar credenciales en GitHub o chat. Consulta metadatos, cobertura y conteos agregados sin PII, dentro de transacción READ ONLY con timeout por sentencia. No certifica cobertura de sucursal/día, no calcula retención, no suma batches vencidos como bajas ni deduce identidad. El perfil de cartera es actual incluso cuando se filtra por fecha de vencimiento; no sirve para medir histórico as-of. Un resultado vacío significa falta de evidencia, no cero churn.

## Próximo checkpoint
1. Obtener salida agregada autorizada, verificar rango histórico y cortes exactos, calidad, duplicados, aliases, datos de ingreso de activos y cobertura de IDs vencidos.
2. Inspeccionar si existe histórico real de alta/baja/renovación o reporte GASCA de membresías/contratos y catálogo de vigencias por producto. Confirmar con responsable significado de Fecha Ingreso, reactivación, vencimiento y traspaso. No crear fórmula basada en racha hasta resolver esto.
3. Construir servicio puro de episodios y supervivencia con fixtures verificados conforme contrato; después mart, permisos/API y Resumen. Si faltan fuentes, mostrar cobertura y métricas no disponibles en vez de inventarlas.

## Validación
Inspección estática de columnas ORM y parsers completada. SQL pendiente de ejecución PostgreSQL e integración; no hay conexión a producción ni ejecución de migraciones/flags. Graphify y checkout local no ejecutados en esta sesión (trabajo vía conector GitHub). No afirmar aceptación ni resultados de negocio.

## Checkpoint de evidencia y segunda hipótesis
La primera auditoría se ejecutó por el operador en PostgreSQL y terminó ROLLBACK. Resultados agregados de negocio se conservan fuera del repositorio público. Se verificó que el corte exacto de activos tiene fechas de ingreso e IDs sin duplicados; la captura es intradía, no se certifica cierre definitivo. El histórico diario de activos no cubre horizontes largos; el histórico de vencimientos tiene cobertura de IdSocio insuficiente y cartera mutable; Venta Total contiene snapshots MTD solapados. No usar rachas ni sumar snapshots como retención.
Nueva fuente confirmada por inspección: `ventas_nuevos_socios_detalle_snapshots` y `ventas_nuevos_socios_detalle_snapshot_rows`, parser y resolver de canonicalidad homónimos. Campos: IDSocio, PIN, sucursal_id, fecha_creacion_at, fecha_pago_at, fecha_renovacion_at, fecha_firma_contrato_at, tipo_membresia y tarifa. Snapshot kind month_to_date. Existe script de backfill histórico. Hipótesis: usar altas verificadas como ancla de cohorte; no afirmar continuidad ni semántica de fechas sin conciliación.
Segunda auditoría: `backend/scripts/ops/track_retention_cohort_source_audit.sql`, misma invocación psql read-only que la primera. Selecciona meses completos canónicos no ambiguos, reporta IDs exactos y coincidencias con activos/vencidos, fechas y duplicados entre meses. Las coincidencias NO son retención; cartera sigue siendo mutable y la fecha de captura debe considerarse para as-of. Pendiente ejecutar por operador. No hay código de mart, API o dashboard aún. No modificar producción.
