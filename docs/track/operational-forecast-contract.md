# Contrato Forecast Operativo

## Objetivo

Definir una sola proyección oficial para los cinco indicadores que se
presentarán en Seguimiento Regional, Centro de Control y Forecast Excel.

Los consumidores no deben recalcular el forecast. Deben recibir y presentar
el resultado del backend.

## Contrato visible

Cada indicador expone:

- `actual_mtd`
- `projected_close`
- `benchmark`
- `benchmark_kind`
- `projected_gap`
- `status`
- `method`
- cobertura del agregado

La brecha general es:

`projected_gap = projected_close - benchmark`

Para Bajas, un valor positivo representa exceso proyectado sobre el límite.

## Ingreso

El contrato recibe la proyección oficial producida por
`build_branch_income_projection_summary()`.

Por sucursal:

- menos de 12 meses operando: `linear_mtd_pace`;
- 12 meses o más: ritmo histórico estable, sujeto a controles de calidad.

Corrección de ingresos (en desarrollo): la curva histórica anterior corresponde
sólo a Venta Total (Ultra). Se aplica exclusivamente al acumulado base, con su
propia fecha; si no supera los controles de calidad, se identifica el respaldo
lineal. Las agregadoras se estiman por su propio corte, usando el total agrupado
si no existe procedencia individual verificada. No se publica un cierre completo
si faltan componentes o no concilian. El cálculo histórico original se conserva
como referencia, no debe volver a aplicarse al total combinado.

Candidato experimental (M2, no activado): por cada fuente, acumulado más mediana
del ingreso restante de los tres meses calendario anteriores completos; respaldo
lineal explícito cuando falte histórico verificado. No se presume cero ante
ausencia. La promoción requiere evidencia prospectiva y aprobaci?n de Finanzas.
No implica cambios a los otros cuatro indicadores.

Los agregados se construyen sumando forecasts de sucursal. No se vuelve a
proyectar el total agregado.

## Venta nueva

Método:

`recent_valid_daily_average_7_calendar_days`

Se usan los deltas diarios válidos de los últimos 7 días calendario y se
requieren al menos 3 deltas válidos.

`projected_close = actual_mtd + recent_daily_average * remaining_days`

La curva weekday existente sigue siendo una regla de pacing contra meta; no es
el forecast de cierre.

## Reactivaciones

Usa la misma metodología de promedio diario reciente que Venta nueva, pero con
su propia serie de deltas.

## Bajas

Método:

`chain_daily_median_share_of_month_close`

La curva se construye con snapshots diarios canónicos de KPI Desempeño de
meses anteriores completos. Para cada día se calcula la mediana histórica del
porcentaje del cierre mensual que ya se había materializado.

`projected_close = actual_mtd / historical_progress_ratio`

Se conserva el número de meses disponibles y P25/P75 en la curva de origen
para auditoría. El contrato operativo usa la mediana.

Campos adicionales:

- `projected_excess`
- `projected_remaining_margin`
- `projected_limit_usage_pct`

## Tienda

Versión inicial oficial:

`recent_valid_daily_average_7_calendar_days`

Usa la misma ventana y mínimos que Venta nueva y Reactivaciones.

`projected_close = actual_mtd + recent_daily_average * remaining_days`

La metodología puede evolucionar cuando exista evidencia suficiente para una
curva histórica propia, pero los consumidores no deben implementar esa lógica
por separado.

## Agregación

Para todos los indicadores:

`scope_projected_close = SUM(branch_projected_close)`

No se permite:

`SUM(actual_mtd) -> volver a proyectar el agregado`

Esto preserva la metodología particular de cada sucursal.

Si una sucursal no tiene forecast disponible, el agregado no publica un
`projected_close` parcial. En su lugar reporta cobertura incompleta.

## Alcance de esta implementación

Este contrato backend no modifica todavía:

- Centro de Control;
- Forecast Excel;
- layout de Seguimiento Regional;
- base de datos;
- migraciones.

El siguiente paso es conectar los consumidores al mismo contrato sin duplicar
fórmulas.


### Evidencia prospectiva de ingresos (M4)

- El registro experimental se prepara en la misma transacción del mart,
  después de sellar su padrón. No requiere otro scheduler.
- La bandera `TRACK_INCOME_FORECAST_SHADOW_ENABLED` está desactivada por defecto.
  Si falla la captura experimental, se registra el fallo y se conserva el mart.
- Cada versión registra un lote inmutable con SHA-256, acumulados, fechas e IDs
  del puente de ingresos, comparables y resultados de los modelos. La evidencia
  permanece aunque se elimine el mart de una vista preliminar reemplazada.
- Los comparadores reproducidos al construir el mart no son un Excel archivado
  ni prueba de consulta por un gerente. La evaluación debe incluir sólo versiones
  publicadas exitosamente y cortes contemporáneos, diferenciados de reconstrucciones.
- Los cierres usados por el candidato experimental son operativos de Track,
  no cierres financieros aprobados. La cobertura diaria es una condición
  conservadora, no prueba de antigüedad ni afiliación contractual.
- El desglose se verifica con los snapshots identificados en el puente del mart;
  la ausencia de fila no acredita cero. Si no se puede verificar una fuente,
  no se inventa el componente. Los respaldos no duplican el total agrupado.
- En el Centro de Forecast el cierre usa el contrato compartido; la trayectoria
  diaria es ilustrativa, y la meta sólo se utiliza para calcular brechas.
- No se promociona el candidato ni se cambian los horarios de ejecución en M4.

- Cuando existe evidencia para la versión exacta, el contrato compartido
  utiliza el sensibilizado corregido conservado en ella (no el candidato).
  Verifica hash, identidad, fechas e importes de origen; no reconstruye
  una cifra divergente ante evidencia inconsistente.
- Las versiones sin evidencia se recalculan y se identifican como tales.
  La existencia de una captura no demuestra que el gerente consultó ese corte.
- Las republicaciones exclusivas de metas conservan el ID de la versión
  de origen de los ingresos; si existe evidencia, consumen su mismo cierre
  corregido sin generar una nueva emisión ni recalcular por cambios de meta.
