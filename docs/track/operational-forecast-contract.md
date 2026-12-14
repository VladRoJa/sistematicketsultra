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

Alcance histórico del contrato anterior a M4:

- Centro de Control;
- Forecast Excel;
- layout de Seguimiento Regional;
- base de datos;
- migraciones.

M4 conecta los consumidores al mismo contrato sin duplicar fórmulas.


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
- La decisión de adopción operativa se documenta en la sección final. No se cambian los horarios.

- Cuando existe evidencia para la versión exacta, el contrato compartido
  utiliza el sensibilizado corregido conservado en ella (no el candidato).
  Verifica hash, identidad, fechas e importes de origen; no reconstruye
  una cifra divergente ante evidencia inconsistente.
- Las versiones sin evidencia se recalculan y se identifican como tales.
  La existencia de una captura no demuestra que el gerente consultó ese corte.
- Las republicaciones exclusivas de metas conservan el ID de la versión
  de origen de los ingresos; si existe evidencia, consumen su mismo cierre
  corregido sin generar una nueva emisión ni recalcular por cambios de meta.

### Explicación para usuarios y revisión estacional (2026-12-11)

- Centro de Forecast: botón «¿Cómo se calcula el Forecast?», con las reglas
  de la política de la versión consultada, respaldo por ritmo diario, fechas de corte,
  cobertura incompleta y comparación independiente de la meta. El modal no
  cambia la política de una versión. Actualizar el texto
  junto con cualquier cambio del contrato de cálculo.
- Reproducción local de la versión 5794: 26/26 sucursales con paridad al
  centavo entre cálculo compartido, Centro de Forecast, Seguimiento Regional
  y hoja Daily Mart Raw. Total corregido 20,896,045.64 MXN; referencia anterior
  20,632,164.61. Esto no prueba precisión del cierre.
- Exploración de estacionalidad, 216 observaciones pareadas, 23 sucursales,
  10 fechas de agosto y noviembre de 2026. WAPE: lineal 4.392%; mediana
  restante de tres meses por fuente 3.295%; restante del mismo mes anterior
  (año previo) para Ultra 5.608%; mezcla a partes iguales de restante reciente
  y mismo mes previo 3.529%; factor estacional sobre restante reciente 10.807%;
  mezcla a partes iguales de factor y restante reciente 5.999%.
  Las variantes estacionales conservan las proyecciones recientes por proveedor.
  Se exigieron las tres referencias del año previo para comparar todos los
  modelos en las mismas observaciones y fecha de captura/creación no posterior
  al origen; esto no certifica publicación contemporánea ni reconstrucción
  sin cambios posteriores. No hay validación prospectiva de diciembre.
- Insurgentes: el ingreso Ultra del día 20 es recurrente, no un evento aislado;
  cayó de 382,324 MXN en diciembre 2025 a 177,507 MXN en noviembre 2026.
  El tipo de ingreso no está identificado en el agregado extraído. No
  introducir reglas por club ni forzar la proyección hacia la meta.
- No introducir estacionalidad adicional. La decisión de adopción operativa posterior
  sustituye la decisión previa de mantener el candidato en sombra.
  Los casos de la exploración y el script reproducible quedaron en la carpeta
  local Estudio Track / QA local M4.

### Decisión operativa posterior (2026-12-11): adoptar 3M

- Aprobado adoptar la mediana de los ingresos restantes de exactamente los
  tres meses calendario anteriores como el Forecast operativo desde la
  activación, sin esperar tres cierres futuros. Esta decisión acepta el riesgo
  de precisión fuera de la muestra; no equivale a validación financiera.
- La bandera de despliegue `TRACK_INCOME_FORECAST_3M_ENABLED` queda apagada
  por defecto hasta autorización de activación. Debe configurarse igual en los
  servicios que generan Track. Crear una nueva versión de Track para el corte
  actual: no reescribir emisiones previas. Al desactivar la bandera, sólo
  futuras versiones vuelven al comparador corregido.
- Cada versión nueva identifica la política oficial y conserva en la misma
  emisión inmutable el Forecast 3M, sensibilizado anterior reconstruido,
  sensibilizado corregido y lineal. Las versiones antiguas conservan su
  comportamiento y se identifican en el modal; una republicación de metas
  hereda la política y la emisión original. Si falla la captura, la versión
  conserva el mart operativo y el pronóstico queda pendiente: no se publica
  otra metodología como sustitución silenciosa.
- Fuentes acumulativas de proveedores: exigir reporte del día comparable y
  del cierre, conciliación del cierre agrupado, evidencia de presencia al inicio
  del mes (primer día o cierre anterior) y presencia en los reportes utilizables
  disponibles. Una fecha sin reporte para toda la cadena no es un cero ni
  invalida por sí sola los dos acumulados verificados. Para Ultra, exigir
  movimientos diarios reconciliados y primera fecha positiva de tienda no
  posterior al inicio del mes. Son indicios operativos conservadores, no
  certificación del contrato ni de la apertura.
- Reproducción aislada de v5794 (no emisión histórica certificada):
  25 sucursales con mediana 3M en las tres fuentes, Serrania lineal,
  26/26 con paridad entre Centro de Forecast, Seguimiento Regional, lector
  Beta y soporte Excel. Total 23,936,571.04 MXN; Independencia 893,077.05,
  Insurgentes 1,383,277.04. La base local reconstruida usa la extracción
  agregada y los IDs del puente conciliados con los importes de la versión.
- Al publicar un cierre canónico de fin de mes con el control activo,
  el pipeline existente ejecuta una evaluación de sólo lectura y registra
  resultados en el log y en la respuesta del trabajo. Identifica el cierre
  operativo y las versiones evaluadas, mide cobertura, error absoluto,
  porcentual y sesgo en casos pareados, por día de corte (5, 10, 11, 15, 20,
  25) y hora local de publicación; el agregado nacional requiere el mismo
  padrón completo. No equivale a hora real de consulta de un gerente. Los
  comparadores se reconstruyen en la captura, no son necesariamente los
  importes archivados de la interfaz previa. La evaluación es repetible
  indicando ID del cierre; no cambia el modelo ni las metas por sí misma.


### Regla exclusiva de diciembre (2026-12-11)

- La política de los meses de enero a noviembre permanece sin cambios. Cuando
  ambas banderas `TRACK_INCOME_FORECAST_3M_ENABLED` y
  `TRACK_INCOME_FORECAST_DECEMBER_ENABLED` están activas, sólo nuevas versiones
  con fecha comercial en diciembre usan `december-national-pace-v1`.
  La segunda bandera queda apagada por defecto; su desactivación afecta
  nuevas versiones, no las emisiones congeladas.
- Ultra usa el promedio aritmético de dos porcentajes nacionales: acumulado al
  mismo día de diciembre dividido por el cierre de cada uno de los dos
  diciembres anteriores. Cada sucursal divide su acumulado real de Ultra
  entre ese porcentaje común, sin usar su meta ni el pronóstico de Finanzas.
  Se usa su propia fecha comercial de Venta Total. Al cierre de mes prevalece
  el ingreso real completo. Wellhub y TotalPass conservan el 3M y sus
  controles de calidad y fechas de corte.
- El perfil se construye sobre snapshots diarios canónicos de Venta Total
  de septiembre a diciembre de los dos años precedentes, disponibles al
  capturar la emisión; se exige trayectoria completa y cierre positivo en
  los ocho meses de cada sucursal. Se usa el mismo conjunto en ambos
  años. Es un proxy de operación madura, no una certificación financiera.
  Para no denominar nacional a un fragmento, se requiere al menos la mitad
  de las sucursales actuales en el conjunto histórico. Si no hay dos
  diciembres utilizables o el porcentaje del corte no es válido, Ultra
  utiliza respaldo lineal explícito; no se alteran las agregadoras.
- Se congela el perfil, sus snapshots, los dos porcentajes y el resultado
  de diciembre en la misma emisión, además del candidato 3M sin modificar.
  La evaluación mensual compara el resultado de diciembre contra el 3M y
  los demás comparadores en los mismos casos. No se modifica automáticamente
  la metodología. No se necesita una nueva migración.
- Comparación retrospectiva de Astra en diciembre 2025: 21 sucursales,
  siete cortes, WAPE 5.04% nacional, 6.10% regional, 8.80% combinado,
  11.41% lineal, 14.00% 3M. Sólo un diciembre anterior utilizable en
  ese backtest; materialización posterior a la fecha simulada, no prueba
  prospectiva. La metodología original de Finanzas no está confirmada.
- Reproducción aritmética local del corte 5794 con los datos extraídos
  y las funciones puras reales: 21 sucursales elegibles en 2024 y 2025,
  avance al día 11 de 39.42133749% y 40.56199295%; promedio 39.99166522%.
  Las 26 referencias 3M coinciden al centavo con el replay anterior.
  Nuevo total: 19,472,563.28 MXN frente a 23,936,571.04 MXN de 3M.
  Esta prueba no sustituye la integración con PostgreSQL. Docker Desktop
  no estaba disponible al realizarla.

### Vigencia de agregadoras (2026-12-14)

- Incidente v5855: Ultra al 14 de diciembre y agregadoras al 11; las 26
  sucursales quedaron parciales por el límite de dos días.
- Las nuevas emisiones 3M y diciembre conservan el último corte válido de
  cada proveedor dentro del mes. Se usa su propia fecha para calcular el
  restante, sin imputar ingresos ficticios al día de Ultra.
- Fuentes ausentes, fechas futuras, otro mes, falta de conciliación o
  evidencia inválida siguen bloqueando el cierre completo. No se cambia la
  selección de snapshots, canonicalidad ni el cierre real.
- La evidencia congelada registra `provider_freshness_policy =
  same-month-observation-v1` y `provider_max_lag_days` en la proyección.
  Control y Centro de Forecast muestran el atraso máximo del alcance si
  supera dos días. El aviso no impide publicar un forecast completo.
- Las emisiones anteriores y el comparador corregido conservan su contrato
  original de antigüedad. No hay cambios de fórmula ni migraciones.
