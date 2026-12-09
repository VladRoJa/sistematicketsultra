# Contrato funcional y técnico — Track: comparativo histórico de socios equivalentes

**Versión:** 1.2
**Estado:** V1.2 implementada en rama de desarrollo; pendiente de CI y autorización de despliegue.
**Fecha:** 9 de diciembre de 2026  
**Ámbito:** Suite Ultra · Track · Comparativo mensual histórico por sucursal

## 1. Objetivo

Ampliar el comparativo mensual histórico de socios para representar la evolución de las membresías activas de Ultra Gym y la ocupación equivalente de las agregadoras. Centralizar las reglas de conversión en una configuración administrable, temporal, auditable y compartida con Track, sin alterar los datos originales de las fuentes.

## 2. Alcance funcional

| Componente | Requisito |
|---|---|
| Comparativo histórico | Incorporar un selector global con las modalidades Socios Ultra, Socios agregadoras y Socios totales. |
| Vista inicial | Socios totales, en cada ingreso a la pantalla. |
| Socios Ultra | Conservar la serie existente desde enero de 2023. |
| Socios agregadoras y totales | Incorporar series desde enero de 2025, con continuidad automática en ejercicios posteriores. |
| Consolidación | Mantener Ultra Gym, Ultra 21 Gyms, Ultra Nuevos y las sucursales autorizadas, conforme a las agrupaciones vigentes. |
| Configuración | Botón «Configurar factores» en el encabezado del comparativo, exclusivo de ADMICORP. |
| Integración | Resolver factores mediante un único servicio compartido con Track y el comparativo histórico. |

No se crea un módulo independiente en el menú lateral. No forma parte del alcance recuperar archivos anteriores a 2025, cambiar las métricas financieras, reconstruir el mart de Track ni rediseñar las gráficas existentes.

## 3. Definiciones y cálculo

- **Socios Ultra (U):** socios activos correspondientes a la fuente y fecha de negocio de la serie histórica vigente.
- **Socios equivalentes (E):** medida de ocupación calculada a partir de las visitas acumuladas del periodo. No representa personas únicas ni membresías contratadas.
- **Visitas (V):** visitas acumuladas del mes correspondientes a un snapshot canónico de la agregadora y la sucursal.
- **Divisor (D):** cantidad positiva de visitas asociada a un socio equivalente; se obtiene de la categoría y regla vigentes.
- **Socios agregadoras (A):** suma de los socios equivalentes de las agregadoras aplicables.
- **Socios totales (T):** suma de socios Ultra y socios equivalentes de agregadoras.

Para cada sucursal, agregadora y corte:

```text
E = V / D
A = E_Wellhub + E_TotalPass
T = U + A
```

El cálculo se realizará con precisión decimal, sin redondeos intermedios. Los valores de socios equivalentes, socios de agregadoras y socios totales se presentarán como números enteros mediante redondeo al entero más próximo con empate hacia abajo: si la parte fraccionaria es estrictamente mayor que 0,5, se redondeará al entero superior; si es menor o igual que 0,5, se redondeará al entero inferior. Ejemplos: 120,49 → 120; 120,50 → 120; 120,51 → 121. Para valores no negativos, aplicar `ROUND_HALF_DOWN` con precisión decimal, sin convertir previamente a coma flotante. Las agregaciones, sumas y demás cálculos derivados se efectuarán sobre los valores sin redondear; el redondeo se aplicará únicamente al resultado final de cada métrica presentada, de manera uniforme en Track, gráficas, tooltips, vistas previas y exportaciones aplicables. Por ello, la suma de los componentes mostrados individualmente puede diferir del total presentado; este último se obtendrá siempre a partir de los valores originales sin redondear. Los totales consolidados serán la suma de las sucursales integrantes autorizadas, no el resultado de aplicar un divisor promedio a las visitas de toda la cadena.

Wellhub utilizará el campo `total_checkins_mtd` agregado por sucursal; TotalPass utilizará `usage_count` de su snapshot mensual acumulado. No se sustituirán visitas por usuarios únicos, visitas pagadas, importes ni ingresos. Las visitas negativas o inválidas no serán admitidas como datos válidos para el cálculo.

## 4. Cobertura, fuentes y temporalidad

### 4.1 Línea base de disponibilidad

El diagnóstico del 9 de diciembre de 2026 confirma 23 cierres mensuales comunes de ambas agregadoras entre enero de 2025 y noviembre de 2026, más el corte provisional común del 8 de diciembre de 2026. La disponibilidad por mes no constituye evidencia de cobertura completa por sucursal.

| Modalidad | Inicio de cobertura prevista |
|---|---|
| Socios Ultra | Enero de 2023 |
| Socios agregadoras | Enero de 2025 |
| Socios totales | Enero de 2025 |

### 4.2 Selección de fuentes

- Reutilizar snapshots estructurados, canónicos y válidos de Warehouse, las fechas de negocio y los aliases de sucursal existentes.
- Para meses cerrados, utilizar el cierre mensual común de las agregadoras y el valor de socios Ultra del mismo cierre para calcular el total. No sustituir silenciosamente un cierre faltante por un corte anterior.
- Para el mes en curso, identificar el último corte común disponible no posterior a la fecha consultada; combinar socios Ultra y agregadoras únicamente si existe una observación Ultra compatible con ese corte. La vista Ultra independiente conserva su fecha y comportamiento vigentes.
- Utilizar un solo snapshot canónico acumulado por fuente y corte. Nunca sumar varios snapshots MTD del mismo mes ni utilizar datos de fechas posteriores.
- Si no existe cierre común, podrá presentarse un corte parcial explícitamente identificado cuando sea compatible entre fuentes; no contará como cierre completo. No se estimarán visitas faltantes ni se proyectará el mes en curso.
- Ante snapshots duplicados para una fecha, reutilizar el criterio determinista del servicio actual y registrar la anomalía para su revisión.
- Mantener el alcance de sucursales y fechas de apertura conforme al catálogo y agrupaciones existentes. No considerar faltante una sucursal cuya no aplicabilidad al periodo esté acreditada.

Cuando no exista una fecha real de apertura registrada, se admitirá evidencia del primer mes operativo, persistida por sucursal con su procedencia y sin atribuir un día exacto de apertura. Una fecha real registrada tendrá prioridad. Antes de dicho periodo, la ausencia de filas de ambas agregadoras se clasificará como no aplicable; la preventa seguirá perteneciendo a la serie independiente de Socios Ultra. La existencia de filas de agregadoras, incluso inválidas, impedirá ocultar una inconsistencia mediante esta regla. Para la inicialización histórica acreditada, Metepec, Saltillo Villalta y Tlalnepantla tienen enero de 2026 como primer mes operativo; Serranía utiliza su fecha real registrada en Aperturas (14 de septiembre de 2026). No se modificarán registros de Aperturas para completar esta evidencia.

### 4.3 Datos ausentes y calidad

Distinguir `completo`, `parcial`, `sin datos`, `sin configuración` y `no aplica`, según la disponibilidad y validez de las fuentes y reglas. Una ausencia de fila, snapshot, factor o asignación no equivale a cero visitas. Solo se representará cero cuando exista evidencia explícita de cero o una no aplicabilidad acreditada y compatible con la métrica.

Cuando falte un componente requerido, no presentar la suma parcial como total completo. En consolidados, no excluir silenciosamente sucursales faltantes: informar cobertura y marcar el valor como incompleto; si se presenta un subtotal observado, identificarlo expresamente como tal. Los años sin observaciones válidas para la métrica elegida no se dibujarán. Los meses faltantes dentro de un año se mostrarán como discontinuidades, sin interpolación ni ceros ficticios.

## 5. Configuración de factores de conversión

### 5.1 Catálogo de categorías

La unidad de configuración será una categoría perteneciente a una agregadora. Las categorías son extensibles y se identifican mediante claves estables, únicas dentro de su agregadora, y nombres de presentación. No podrán eliminarse físicamente categorías referenciadas por reglas o asignaciones históricas. La desactivación impedirá nuevas asignaciones sin invalidar periodos anteriores.

Catálogo inicial:

| Agregadora | Categoría | Divisor de referencia |
|---|---|---:|
| Wellhub | General | 10 |
| TotalPass | GO | 12 |
| TotalPass | TP1 | 10 |
| TotalPass | TP1+ | 10 |
| TotalPass | TP2 | 10 |
| TotalPass | Histórico estimado | 10 |
| TotalPass | Clasificación pendiente | 10 |

Las categorías de referencia no implican la confirmación del plan comercial de una sucursal. «Histórico estimado» identifica expresamente el criterio analítico anterior al tabulador vigente. «Clasificación pendiente» conserva el divisor operativo conocido sin atribuir una categoría comercial no verificada.

### 5.2 Reglas de vigencia del divisor

Cada regla contendrá agregadora, categoría, divisor, fecha de inicio de vigencia y metadatos de auditoría. El divisor se capturará mediante un input numérico editable, admitiendo valores enteros y decimales positivos, finitos y representables con la precisión definida en el esquema. Se rechazarán cero, negativos, valores no numéricos y fuera de rango tanto en interfaz como en backend.

La vigencia se resolverá mediante la última regla aplicable a la fecha de negocio del periodo, sin solapamientos ni ambigüedades. Para datos acumulados mensualmente, las fechas de inicio de vigencia de factores y asignaciones deberán corresponder al primer día del mes. No se prorratearán visitas MTD utilizando factores distintos dentro del mes sin disponer de fuentes desagregadas que lo permitan.

Una regla nueva no eliminará la historia. Las correcciones retroactivas estarán permitidas mediante una revisión auditada, con vista previa y confirmación explícita. La resolución deberá ser determinista incluso cuando se corrija una regla con la misma fecha efectiva.

### 5.3 Asignaciones por sucursal

Cada sucursal tendrá una asignación temporal de categoría por agregadora. La asignación y el divisor constituyen entidades independientes: cambiar una categoría de sucursal no modifica el divisor de otras sucursales; cambiar un divisor de categoría afecta a las sucursales asignadas a dicha categoría durante su vigencia.

La administración admitirá una sucursal individual y selección masiva de sucursales del catálogo autorizado. Las operaciones masivas serán atómicas y mostrarán el conjunto afectado antes de confirmar. No se utilizará un grupo dinámico ambiguo para reinterpretar retroactivamente sucursales incorporadas con posterioridad.

Se resolverá como máximo una categoría y un divisor por sucursal, agregadora y fecha. La ausencia de una asignación o regla aplicable producirá un estado de configuración faltante, no un divisor implícito.

### 5.4 Configuración inicial y continuidad

| Periodo | Agregadora | Configuración inicial |
|---|---|---|
| Desde enero de 2025 | Wellhub | Categoría General, divisor 10. |
| Enero de 2025 a marzo de 2026 | TotalPass | Categoría Histórico estimado, divisor 10. |
| Desde abril de 2026 | TotalPass | Preservar el tabulador operativo existente: GO, divisor 12; restantes, divisor 10. |

Para la asignación vigente desde abril de 2026, conservar las ocho sucursales del conjunto `TP_GO_DIV_12` del servicio existente: CARROUSEL_TJ, SANTA_FE, INDEPENDENCIA, LOMA_BONITA, SEND_MXL, VILLA_VERDE, PABELLON_RTO y SAN_LUIS. Las dieciocho del conjunto `TP_DIV_10` conservarán divisor 10 y se asignarán a «Clasificación pendiente» hasta disponer de su categoría comercial validada. No inventar asignaciones TP1, TP1+ o TP2.

La inicialización deberá ser idempotente, respetar el catálogo canónico y no sobrescribir configuraciones posteriores. La fecha de apertura y aplicabilidad de cada sucursal continuarán rigiendo la presentación histórica. El periodo estimado se identificará en los metadatos y tooltips; no se presentará como reconstrucción comercial exacta. Los factores podrán ajustarse retroactivamente desde la configuración cuando se obtenga información acreditada.

## 6. Experiencia de usuario

### 6.1 Comparativo mensual

El selector global estará ubicado en el encabezado, con las opciones «Socios Ultra», «Socios agregadoras» y «Socios totales». La selección inicial será «Socios totales». Todas las gráficas y sus consolidados se actualizarán simultáneamente, sin navegación ni recarga completa. Mantener colores por año, escalas apropiadas, orden de sucursales, diseño y actualización automática existentes.

Los tooltips mostrarán valor, métrica, periodo, fecha efectiva de corte y estado de cobertura. Para agregadoras y totales incluirán el desglose por agregadora y socios Ultra cuando corresponda, así como identificación de estimaciones históricas. Los cortes provisionales conservarán el estilo diferenciado del mes en curso. El indicador de cobertura corresponderá a la modalidad seleccionada y distinguirá meses cerrados de cortes parciales.

### 6.2 Administración

El botón «Configurar factores» abrirá un diálogo o panel integrado en la pantalla, con acceso a:

1. Catálogo de categorías: alta, edición de atributos permitidos y desactivación controlada.
2. Factores: categoría, divisor numérico, inicio de vigencia e historial.
3. Asignaciones: sucursal o selección masiva, categoría e inicio de vigencia.
4. Historial de cambios: actor, momento, vigencia, valores anteriores y posteriores.

Antes de guardar un cambio se mostrará el alcance temporal, sucursales afectadas, regla anterior y propuesta. Para cambios retroactivos, mostrar además el impacto calculado sobre los periodos disponibles y ejemplos de variación en socios equivalentes y totales. Los resultados de la vista previa identificarán datos faltantes y estimaciones; no modificarán la configuración ni los datos originales.

Después de confirmar un cambio válido, actualizar las lecturas afectadas de Track y comparativo, invalidando cachés pertinentes. No ejecutar nuevamente ingestas ni modificar versiones del mart como mecanismo de actualización.

## 7. Seguridad y auditoría

- El botón y la administración estarán reservados exclusivamente a ADMICORP. Otros usuarios con acceso vigente a Track podrán consultar las gráficas y utilizar las tres modalidades, dentro de su ACL de sucursal y recurso.
- El backend verificará la identidad o autorización corporativa específica de ADMICORP mediante los mecanismos existentes, además del acceso al recurso. No ampliar el permiso a todos los administradores por defecto ni confiar en un nombre de usuario recibido del cliente, en el menú o en controles visuales.
- Proteger todas las operaciones administrativas, incluidas lecturas de configuración e historial, altas, correcciones, asignaciones masivas y vistas previas. Denegar solicitudes no autorizadas aunque se invoque directamente la API.
- Registrar actor autenticado, fecha y hora, entidad, operación, valores anteriores y posteriores, fecha efectiva, alcance y motivo de los cambios. Las revisiones de auditoría serán persistentes y no editables desde la interfaz operativa.
- Validar integridad referencial, pertenencia de categoría a agregadora, vigencias, duplicidades y concurrencia. Un cambio concurrente invalidará una vista previa obsoleta en lugar de sobrescribir silenciosamente otra revisión. Guardar cambios y auditoría en una misma transacción.
- No exponer datos personales de visitantes en las nuevas vistas, respuestas ni registros operativos.

## 8. Implementación e integración

- Backend Flask: reutilizar `backend/app/warehouse/services/track_socios_equivalentes_service.py` como punto de integración de la resolución de factores; identificar previamente sus consumidores. Ampliar el servicio para resolver configuración temporal persistente y compartirla entre las lecturas de Track y el comparativo.
- Warehouse: mantener RAW FIRST, canonicalidad, aliases y trazabilidad de los snapshots de Wellhub y TotalPass. Los datos originales permanecen inmutables respecto de esta funcionalidad.
- Persistencia PostgreSQL/SQLAlchemy: modelar catálogo, revisiones de factores y asignaciones temporales con restricciones e índices adecuados. Todo cambio de esquema requerirá migración Alembic, inicialización idempotente y estrategia de reversión documentada.
- Frontend Angular standalone/Material: integrar selector y administración en el componente existente; mantener TypeScript, HTML y CSS separados, servicios REST mediante `environment.apiUrl` y hash routing. Reutilizar componentes, servicios y guards existentes.
- Contrato de lectura: devolver por periodo y sucursal los valores Ultra, Wellhub equivalente, TotalPass equivalente, agregadoras y totales, estados de cobertura, fechas de fuente y referencia de la versión de configuración. Mantener compatibilidad de los consumidores existentes; no eliminar campos del servicio actual.
- Contrato administrativo: operaciones equivalentes a consultar catálogo y reglas, crear/desactivar categorías, consultar vigencias y asignaciones, previsualizar y confirmar cambios, y consultar auditoría. Los nombres finales de rutas y modelos se determinarán al revisar las convenciones del repositorio.
- Obtener las series históricas de manera agrupada, evitando consultas repetitivas por gráfica o sucursal y cálculo en el navegador. Cualquier caché deberá incluir la versión de configuración, las fechas de corte y el alcance autorizado, e invalidarse al modificar reglas o fuentes.
- No modificar ingresos, visitas, snapshots, mart, versiones de Track, reglas de canonicalidad ni las métricas ajenas al alcance. Los equivalentes se calculan como una proyección de lectura sobre fuentes y configuración.

## 9. Criterios de aceptación

| ID | Criterio verificable |
|---|---|
| CA-01 | Al ingresar se muestra Socios totales; cambiar el selector actualiza todas las gráficas y consolidados. |
| CA-02 | La modalidad Ultra conserva sus valores y cobertura desde 2023. Agregadoras y totales comienzan en 2025 y no dibujan 2023–2024 sin datos. |
| CA-03 | Los 23 cierres comunes y el corte provisional diagnosticados se procesan con la cobertura real por sucursal. Los faltantes no se convierten en cero ni se muestran como cierres completos. |
| CA-04 | Para idéntico corte y configuración, el comparativo y Track devuelven los mismos equivalentes por sucursal; las agregaciones no acumulan errores de redondeo. |
| CA-05 | El tabulador inicial conserva exactamente los cálculos sin redondear vigentes desde abril de 2026; su presentación aplica la regla de redondeo del contrato. El periodo enero 2025–marzo 2026 se identifica como estimado. |
| CA-06 | El divisor acepta valores positivos configurables, incluidos decimales; rechaza entradas inválidas en cliente y servidor. |
| CA-07 | Crear una nueva vigencia de factor o asignación modifica solo los periodos y sucursales afectados. El historial anterior permanece trazable. |
| CA-08 | La vista previa no produce escrituras; confirmar un cambio autorizado guarda datos y auditoría atómicamente y actualiza ambos consumidores. Una vista previa obsoleta se rechaza. |
| CA-09 | ADMICORP puede administrar desde el botón del encabezado; los demás usuarios no ven el botón y reciben una denegación al invocar directamente operaciones administrativas. |
| CA-10 | Los usuarios conservan el alcance de sucursales autorizado; no se filtran datos de otros recursos mediante consolidados, vistas previas o caché. |
| CA-11 | No se alteran las visitas originales, ingresos, snapshots ni versiones del mart al consultar o modificar factores. |
| CA-12 | Se conservan actualización automática, leyendas, colores, tooltips y distinción de cortes provisionales; el indicador de cobertura cambia según la modalidad. |
| CA-13 | La migración y la inicialización son reproducibles, idempotentes donde corresponda, compatibles con la versión existente y cuentan con procedimiento de reversión verificable. |
| CA-14 | Los equivalentes y totales se presentan como enteros: 120,49 y 120,50 producen 120; 120,51 produce 121. El redondeo se aplica al resultado final, no a cada componente antes de agregar; Track, gráficas, tooltips, vistas previas y exportaciones aplicables utilizan el mismo criterio. |

## 10. Validación y entrega

Trabajar como un paquete funcional en rama aislada desde `main` actualizado, revisar `AGENTS.md` y las instrucciones locales. Aplicar pruebas focales durante el desarrollo y CI integral al cierre. La validación cubrirá cálculo decimal y redondeo al entero con empate hacia abajo (incluidos valores exactamente iguales a 0,5 y agregaciones sin redondeos intermedios), vigencias, categorías, permisos de API, sucursales faltantes, meses de transición, cierres y cortes parciales, concurrencia, auditoría, migración y regresión de Track.

El contraste con datos reales se realizará mediante consultas de solo lectura autorizadas, incluyendo diciembre de 2025, marzo y abril de 2026 y el último corte operativo. Se documentarán la cobertura por sucursal, los resultados de regresión, las limitaciones verificadas y el procedimiento de despliegue y reversión. Las pruebas sintéticas no se presentarán como evidencia de datos reales.

Entregar una PR con alcance, cambios, resultados de pruebas, evidencia y riesgos pendientes. No se autoriza por este contrato el merge, la ejecución de migraciones en producción, el despliegue ni la activación de funcionalidades productivas. No editar código directamente en el servidor.

## 11. Estabilización V1.2 (prevalece sobre las reglas anteriores de visualización)

- Solo Ultra conserva el mes en curso provisional. Agregadoras y Totales muestran cierres exactos de meses anteriores, sin extrapolación ni sustitución por un corte parcial.
- Totales muestra 2023-2024 como histórico solo Ultra. Desde 2025 presenta Ultra más equivalentes disponibles para las sucursales aplicables; los componentes ausentes permanecen nulos, y el tooltip identifica cobertura incompleta y fuentes faltantes. Agregadoras mantiene sus discontinuidades cuando faltan componentes requeridos.
- Con flag activo, preload_socios=true devuelve las tres modalidades en monthly_branch_year_overlays y conserva sections compatible. El cliente reutiliza el resultado en memoria; refresca al actualizar el reporte o guardar factores. No se crea caché persistente.
- Selector segmentado naranja, cifra del último punto por año, lineales primero, filtros junto a barras y detalles informativos colapsados.
- No cambia la semántica operativa MTD del Track diario ni el esquema. La vista previa administrativa conserva el cálculo estricto de componentes del Track; el subtotal conocido es una regla de presentación del comparativo mensual.
- Validación local: copia analítica hasta 2026-12-09; 12 cierres de 2025 y 11 de 2026 visibles en Totales, 11 con cobertura incompleta identificada (Insurgentes y Saltillo Villalta). Playwright/Edge: navegación, selector sin solicitudes adicionales, años, cifras, detalle, desplegables y anchos 1920/1366/768/390 sin desbordamiento de página. Laboratorio no habilita otros módulos.
