# Suite Ultra — Contrato de recuperación de churn mensual

**Versión:** 1.1.0 · **Fecha:** 2026-11-30 · **Estado:** autorizado para iniciar implementación; activación no autorizada
**Dominio:** Marketing / Warehouse / Campaign V2 / Control de Automatizaciones
**Zona de negocio:** America/Tijuana
**Activación:** OFF por defecto; este documento no autoriza envíos, gastos, despliegue ni cambios productivos.

## 1. Propósito y alcance

Recuperar membresías de pago vencidas durante el mes calendario en curso mediante contacto semanal por WhatsApp, con tratamiento diferenciado según adeudo y mensajes progresivos. No es una campaña de reactivación histórica, cobranza de cargos rechazados ni prevención de baja asistencia. No concede descuentos, condonaciones o cambios de tarifa. No modifica los cálculos de churn existentes.

**Reglas aprobadas en conversación:** lunes después de cobranza vencida; vencimientos del mes actual; membresías de pago de al menos un mes (excluir Rewards y demás pases no elegibles); adeudo cero recibe liga de pago; adeudo positivo recibe invitación a sucursal sin liga; repetir cada lunes mientras continúe elegible; utilizar las ocho plantillas propuestas en secuencia individual, configurables. La elegibilidad comercial se determina cruzando Tarifa con Aplica KPI del reporte de socios activos de cierre del mes anterior; las plantillas se registrarán desde Suite Ultra por el flujo existente de iVentas.

Las decisiones de diseño que se especifican a continuación son propuestas de implementación conservadoras, no nuevas autorizaciones de negocio. Los pendientes de §12 deben resolverse antes de activar envíos; la preparación en seco puede avanzar sin resolver identificadores reales de proveedor.

## 2. Fuentes y contrato de datos

Fuente operativa: cartera estructurada `socios_vencidos_cartera` y servicios existentes de Socios Vencidos. La documentación actual (`docs/warehouse/socios_vencidos_cartera.md`) establece que la clave de episodio es `(sucursal_key, pin, fecha_vencimiento_date)` y que la ingesta conserva metadatos y hash aunque elimine el XLSX tras commit exitoso. Reutilizar el flujo de sincronización existente. El XLSX de vencidos contiene IdSocio, pero en main fd51c377 el parser y la cartera no lo conservan. Antes de autorizar un envío A se requiere preservar ese ID mediante el flujo de ingesta (incluida migración si procede), o una fuente de identidad inequívoca verificada y aprobada. No usar PIN, teléfono o nombre como sustituto de IdSocio. No volver a descargar salvo recuperación de fuente necesaria y aprobada. La cartera histórica no acredita por sí sola que el socio siga vencido.

Referencia inspeccionada: `Reporte Socios Vencidos (2).xlsx`, hoja `Sheet1`, encabezados de fila 2:

| Campo Gasca | Función |
|---|---|
| Pin | Identidad del episodio junto con sucursal y vencimiento |
| Nombre | Personalización, si la plantilla la requiere |
| Fecha Vencimiento | Ventana mensual, en fecha de negocio |
| Fecha Último Pago | Contexto y auditoría; no prueba por sí sola duración ni recuperación |
| Tarifa | Clasificación comercial |
| Teléfono | Canal de contacto, normalizado por helpers existentes |
| Sucursal | Sucursal comercial y resolución de canal autorizado |
| Adeudo | Segmentación con decimal exacto |
| IdSocio | Identidad de socio, cruce y variable de liga de pago |

El archivo también contiene Género, Edad y Correo; no son necesarios para el envío. No exportarlos ni copiarlos a logs. Se observan tarifas como `MES REWARD`, `BORRON Y CUENTA NUEVA 6 MESES` y `ANUALIDAD DE $4,999.00 3 MESES DE REGALO`; no hay columna explícita de duración o condición de pago. La regla comercial aprobada es Aplica KPI del cierre anterior, no inferencias a partir del nombre de tarifa. El archivo de activos adjunto tiene encabezados Tarifa, Aplica KPI e ID Socio; en el modelo `SociosActivosSnapshotRowORM` se conserva `tarifa`, `aplica_kpi` booleano e `id_socio`.

Cruzar contra la fuente actual de socios activos utilizando identidad estable y aliases de sucursal ya existentes; comprobar vigencia/estado con el resolver existente. Validar cobertura, frescura, integridad y fecha efectiva de las fuentes. Conservar identificadores de snapshot/batch, fechas de datos y snapshot de referencia KPI. Son dos referencias distintas: cierre anterior para clasificación y snapshot actual para excluir activos. No asumir datos al día 30 cuando el reporte solo cubra hasta el 29. Si la cobertura/actualidad no cumple los criterios acordados, diferir o bloquear la sucursal afectada; nunca interpretar falta de datos como socio vencido. No usar el XLSX de ejemplo como audiencia productiva.

## 3. Calendario, orden y reanudación

- Lunes, fecha local, después de que la automatización de cobranza vencida correspondiente al mismo corte termine. Confirmar su job_key real y evidencia terminal en el repositorio y operación: no confundir fin de descarga Gasca con fin de los envíos de cobranza, ni asumir que cobranza vencida y cobranza de rechazados son el mismo job.
- Ventana de vencimientos: primer día del mes a fecha efectiva del corte inclusiva, nunca posterior al día de ejecución. No arrastrar pendientes de meses anteriores. Ejemplo: lunes 30/11/2026 → 01/11 a 30/11 si hay cobertura hasta el 30; lunes 07/12/2026 → 01/12 a 07/12. Fechas posteriores excluidas.
- Si el job previo está pendiente, esperar mediante scheduler sin bloquear threads ni web workers. Si hay rechazo definitivo o resultado incierto del job previo, no asumir éxito; aplicar política de dependencia por sucursal (§12), auditar y aislar fallos. No enviar fuera del lunes por recuperación automática tardía sin regla explícita.
- Una ejecución lógica por lunes, persistente ante reinicio, con exclusión mutua y reanudación idempotente. Respetar prioridad de Track y ventanas de trabajo existentes. Liberar sesión SQLAlchemy por ciclo.

## 4. Elegibilidad y catálogo de tarifas

Evaluar nuevamente cada lunes, y revalidar estado/consentimiento antes del envío cuando el pipeline lo permita; si la información congelada cambió, cancelar o excluir mediante el flujo gobernado, nunca modificar un manifiesto autorizado en sitio.

1. Episodio dentro de la ventana mensual y socio todavía vencido, no activo ni recuperado. Resolver registros contradictorios o múltiples episodios vigentes sin seleccionar arbitrariamente.
2. Construir la clasificación de tarifas dinámicamente desde el snapshot canónico de Socios Activos de cierre del mes anterior (fecha exacta del último día de ese mes; elegir versión canónica según captura e ID). Normalizar por `normalize_marketing_tariff_key` existente y agrupar por tarifa, no por socio. Todos los registros de la tarifa con `aplica_kpi=True` → `ELIGIBLE`; todos `False` → `EXCLUDED`; ausencia → `UNCLASSIFIED`; mezcla de True/False o dato inválido → `CONFLICT`. Solo `ELIGIBLE` entra al pool. Si falta el snapshot exacto, bloquear la preparación; no sustituirlo por el reporte actual ni por un Excel local. Registrar fecha e ID del snapshot para reproducibilidad.
3. No mantener un catálogo manual nuevo ni utilizar heurísticas de palabras. Rewards, pases gratuitos y demás no-KPI quedan fuera por la regla aprobada. Tarifa desconocida o contradictoria se excluye y se reporta sin bloquear las otras tarifas. La revisión de excepciones requiere evidencia comercial y autorización antes de modificar reglas. El usuario observó seis registros sin cruce en la muestra de noviembre; no se usa ese número como constante ni como audiencia productiva.
4. IdSocio válido, teléfono válido y no suprimido; respetar consentimiento, listas de exclusión y reglas Campaign V2. Si falta nombre para plantilla personalizada, bloquear ese destinatario o usar solo una variante previamente aprobada (no inventar nombre).
5. Deduplicar por identidad de socio y episodio; máximo un mensaje de este programa por socio y lunes. Detectar teléfonos compartidos entre identidades distintas a través de todas las sucursales y ambos segmentos; excluir ambiguos y registrar motivo, en especial si la liga personalizada podría apuntar a otra persona. No seleccionar el primer registro ni repartir un teléfono entre campañas.
6. Adeudo decimal: exactamente 0 → A; mayor que 0 → B. Nulo, negativo, no interpretable o contradictorio → revisión, sin envío. No redondear para convertir una deuda positiva en cero. No incluir importes de deuda en mensajes.

## 5. Secuencia de contactos

Cada episodio mantiene historial persistente por segmento. Primer contacto en el segmento actual empieza en 1; siguientes contactos aceptados avanzan 2, 3 y 4. Si cambia de segmento, iniciar o retomar el progreso registrado en el nuevo segmento, sin borrar historia. No más de un contacto por semana aunque cambie adeudo. Si cambia de sucursal o identidad del episodio, comprobar que no se duplica el contacto del socio en el mismo corte.

Propuesta para resolver el caso de cinco lunes: máximo cuatro textos distintos; después del tercero, usar plantilla 4 únicamente en el último lunes del mes. Si el cuarto contacto ocurre antes, repetir una plantilla intermedia aprobada (preferentemente 3), dejando el cierre para el último lunes. En el último lunes los socios nuevos reciben su primer contacto; los contactos 2 y 3 no se saltan automáticamente. La variante 4 solo se habilita si corresponde al cierre y el socio ya tuvo al menos tres contactos aceptados en ese segmento. Esta política de cadencia queda pendiente de ratificación (§12).

Progreso únicamente con aceptación inequívoca de iVentas (`SUBMITTED` o evidencia equivalente del destinatario/lote conforme al manifiesto), no con preparación, encolado ni lectura. Rechazo definitivo previo a envío no avanza contador. Resultado incierto (`REVIEW_REQUIRED`, `RECONCILIATION_REQUIRED`) bloquea reenvío automático y avance hasta conciliación. La semana siguiente se omite ese socio mientras persista incertidumbre. Reconciliar sin duplicar y sin confundir aceptación con entrega. Si el socio se reactiva, detener mensajes de ese episodio; un vencimiento posterior constituye nuevo episodio, sujeto al límite semanal y cruce actual.

Ejemplo de secuencia habitual:

| Vencimiento | Lunes 9 | Lunes 16 | Lunes 23 | Lunes 30 |
|---|---|---|---|---|
| 5 nov. | A1 | A2 | A3 | A4 |
| 14 nov. | — | A1 | A2 | A3 |
| 20 nov. | — | — | B1 | B2 |
| 28 nov. | — | — | — | A1 |
| 14 nov., recuperado antes del 23 | — | B1 | Excluido | Excluido |

## 6. Catálogo de plantillas — textos base aprobados

Claves lógicas propuestas, no IDs reales iVentas. Mantener contenido, variables y versión congelados en cada manifiesto. Registrar las ocho plantillas en iVentas mediante la gestión existente de Suite Ultra, sin envío de campaña. Consultar estado real de aprobación y certificación por canal. Configurar asociación por programa, segmento, etapa y canal emisor efectivo en el catálogo existente, con override de sucursal solo si la infraestructura lo soporta. No hardcodear IDs. Todos los bindings deben estar aprobados por proveedor, activos y certificados conforme a las reglas de Campaign V2. No usar fallback silencioso si falta una plantilla.

Para segmento A, el placeholder lógico `{{liga_pago}}` representa `https://pago.ultragym.com.mx?sid={{member_id}}`. Reutilizar el binding existente de `member_id` (en la plantilla de iVentas puede ser `{{1}}` o la posición que corresponda según la configuración real). No concatenar el nombre o PIN en lugar de IdSocio. La numeración real de variables se define al registrar cada plantilla. El segmento B nunca incluye URL de pago. Categoría de proveedor y aprobación pendientes; no simular una clasificación para eludir restricciones.

### A1 — `churn_sin_adeudo_01` — Recordatorio

¡Hola, {{nombre}}! 💪

Tu membresía Ultra Gym ha vencido, pero tus metas siguen en pie.

Renueva en línea y continúa entrenando con nosotros.

🔗 {{liga_pago}}

### A2 — `churn_sin_adeudo_02` — Motivación

¡No dejes que una pausa se convierta en un abandono! 🔥

Todo el esfuerzo que has invertido merece continuar. Retoma tus entrenamientos en Ultra Gym.

Renueva aquí: {{liga_pago}}

### A3 — `churn_sin_adeudo_03` — Facilidad

¡Volver a Ultra Gym es más fácil de lo que imaginas!

Renueva tu membresía desde tu celular y vuelve a entrenar.

📲 {{liga_pago}}

### A4 — `churn_sin_adeudo_04` — Cierre de mes

¡Termina el mes retomando tus metas! 💪

Todavía estás a tiempo de volver a Ultra Gym y continuar trabajando en tu mejor versión.

Reactiva tu membresía: {{liga_pago}}

### B1 — `churn_con_adeudo_01` — Acercamiento

¡Hola, {{nombre}}! 👋

Queremos que sigas formando parte de Ultra Gym.

Visita nuestra sucursal y consulta las opciones disponibles para recuperar tu membresía.

¡Te esperamos!

### B2 — `churn_con_adeudo_02` — Acompañamiento

Sabemos que a veces necesitamos hacer una pausa, pero eso no significa renunciar a nuestras metas. 💪

Acércate a Ultra Gym. Nuestro equipo puede ayudarte a revisar las opciones para retomar tu membresía.

### B3 — `churn_con_adeudo_03` — Recuperación

¡Queremos verte entrenando nuevamente! 🔥

Visita tu sucursal Ultra Gym y pregunta cómo puedes recuperar tu membresía.

Tu siguiente entrenamiento está más cerca de lo que crees.

### B4 — `churn_con_adeudo_04` — Cierre de mes

Un nuevo mes está por comenzar. ¿Qué mejor momento para retomar tus metas?

Acude a Ultra Gym y consulta con nuestro equipo las opciones para recuperar tu membresía.

¡Nos encantará verte de regreso!

## 7. Arquitectura e integración

Reutilizar Campaign V2, catálogo de plantillas, rutas de canal, preflight, congelamiento, cotización/reserva de cuota, autorización gobernada, manifiesto, worker, conciliación y snapshots analíticos. El scheduler orquesta; nunca invoca directamente iVentas. No crear otra infraestructura de campañas ni duplicar permisos.

Referencias verificadas en `main` durante la preparación de este contrato:

- `AGENTS.md`: convenciones y autorización.
- `docs/warehouse/socios_vencidos_cartera.md`: fuente histórica y clave de episodio.
- `docs/operaciones/COBRANZA_MULTIBRANCH_V1.md`: flujo gobernado multicucursal, teléfonos ambiguos, excepción de canal, binding de pago, estados y recuperación.
- Rutas localizadas mediante búsqueda de código, a inspeccionar íntegramente antes de implementar: `backend/app/warehouse/services/socios_vencidos_repository.py`, `socios_vencidos_parser.py`, `socios_vencidos_cartera_sync_service.py`, `backend/app/warehouse/jobs/cobranza_iventas_multibranch.py`, `backend/app/services/automation_control/cobranza_multibranch_observation_service.py`. Referencia del scheduler: `backend/app/warehouse/scheduler/reports_scheduler_worker.py` (confirmar registro y dependencia real).

Agrupar por sucursal comercial, segmento, plantilla efectiva y lunes. Una sucursal puede tener hasta ocho cohortes lógicas, normalmente menos; no crear campañas vacías. Nombre estable sugerido: `RECUPERACION CHURN - AAAA-MM-DD - SUCURSAL - A01` (o B01, etc.). Guardar clave lógica, versión de plantilla, roster, cutoff, source IDs y fingerprint; usar claves persistentes únicas y transacciones para impedir creación doble y despacho duplicado. Si cambia contenido tras freeze, exigir nuevo preflight y autorización conforme al sistema existente, nunca sustituir un envío incierto.

Persistir solo los datos indispensables para ejecución e historial: programa, fecha de corte, episodio/socio, sucursal, segmento, etapa, plantilla, campaign/job/recipient IDs, resultado, timestamps, motivo de exclusión y referencias de fuentes. Reutilizar modelos existentes si permiten identidad y consultas correctas; si no, migración Alembic revisable con constraints e índices. No proponer una tabla paralela de socios ni copiar PII innecesaria. Sin datos personales en logs o panel general.

## 8. Control operativo, seguridad y fallos

Flag independiente OFF por defecto; fecha de inicio, roster explícito, operador técnico autorizado, modo preview/dry-run y configuración de bindings. Nombres físicos de flags y APIs se decidirán al verificar convenciones del repositorio. Ningún flag global de cobranza habilita por sí solo este programa. Autorización backend por acción, rol, sucursal y recurso; preservar ACL y restricciones existentes. No otorgar permisos nuevos de manera implícita. Acceso de lectura al panel y permiso de configuración/envío separados según matriz vigente.

Antes de activar: preview por sucursal y segmento, cantidades, exclusiones, costos cotizados, aprobación de alcance y cuotas reales; no imponer ni eliminar topes arbitrarios. Reutilizar gates existentes y congelar audiencia. Fallos locales de datos/plantilla/canal/cuota aíslan cohortes o sucursales; fallos globales de permisos, configuración o fuente compartida bloquean el programa. No reenviar automáticamente ante respuesta incierta. El operador podrá usar conciliación y recuperación gobernada existentes con evidencia de rechazo definitivo y revalidación de elegibilidad. No ampliar población, saltar guard ni crear un segundo envío para compensar un timeout.

Panel Control de Automatizaciones: nuevo job independiente (clave lógica propuesta `reports.churn_mensual_iventas`), próxima/última ejecución, cobertura y dependencia, sucursales esperadas/procesadas, cohortes, exclusiones por motivo, campañas y jobs, estado real de proveedor. Diferenciar `SKIPPED`, preparado, en cola, ejecutando, aceptado, revisión requerida y fallo; reutilizar estados oficiales cuando existan. No pintar corte completo como éxito si solo terminó Gasca. Configuración de ocho plantillas y vista de clasificación KPI/excepciones en el espacio administrativo existente o extensión mínima autorizada; no nuevo módulo de permisos.

## 9. Medición y atribución

Por lunes, mes, sucursal, segmento y etapa: universo, elegibles, excluidos (motivos no solapados o métricas explícitamente multicausa), contactados/aceptados, entrega, lectura y estado desconocido; recuperados mediante transición a activo verificada y fecha posterior al contacto; recuperación observada = socios únicos recuperados/contactados aceptados, con denominador y ventana de observación visibles. Contar por episodio y por socio con métricas claramente separadas. No atribuir automáticamente una recuperación a todas las plantillas recibidas: conservar historial; para desglose comercial usar último contacto aceptado antes de la recuperación (propuesta), sin afirmar causalidad.

Ingresos de reactivación: solo transacciones verificadas con IdSocio, fecha y reglas BI aprobadas, sin duplicación. Puntos de churn recuperados: usar denominador y definición oficial de churn ya existente y reconciliar con BI; no inventar fórmula ni modificar Track. Separar recuperación observada de incremento causal; si se quiere medir efecto incremental, definir grupo de control en una fase aprobada posterior. No retrasar la automatización por falta de una métrica de atribución avanzada: dejarla pendiente y no mostrar estimaciones como datos reales.

## 10. Paquetes de implementación

**Paquete 1 — Preparación y preview.** Consultar snapshot canónico de cierre anterior y snapshot actual; construir clasificación KPI, consultar últimos episodios del mes, excluir activos y conflictos, segmentar adeudo, validar cobertura, teléfonos, identidad y exclusiones. Generar preview agregado y trazable sin enviar ni persistir campañas. Registrar las ocho plantillas desde el flujo existente de Suite Ultra e iniciar aprobación por canal, sin autorizar mensajes. Resolver conservación de IdSocio antes de habilitar audiencia final. QA focal con fixtures y preview real solo en entorno autorizado.

**Paquete 2 — Automatización completa y control.** Configuración de bindings por canal/etapa, estado por episodio, trigger lunes/dependencia, integración con Campaign V2, idempotencia persistente, panel Control de Automatizaciones, recuperación observada y control de fallos. Flag OFF; pruebas simuladas, reinicio, concurrencia e integración. La atribución avanzada de ingresos/puntos churn puede quedar pendiente sin bloquear el piloto. CI integral al cierre. Merge, despliegue, activación y envío real requieren autorizaciones independientes.

Estos paquetes son orden de dependencias, no obligación de abrir un PR por tarea ni de pedir aprobación por cada tarea rutinaria. Definir rama y archivos afectados al iniciar, respetando instrucciones del repositorio. Pilotaje limitado a roster aprobado con preview y costo antes de envío, si posteriormente se autoriza.

## 11. Criterios de aceptación / matriz mínima de QA

| ID | Prueba | Resultado esperado |
|---|---|---|
| CA01 | Lunes, dependencia terminal autorizada | Un corte lógico, solo después de cobranza vencida |
| CA02 | Martes o dependencia en curso | No despacho; espera/omisión auditable |
| CA03 | Cruce de mes, fecha futura, corte hasta ayer | Ventana correcta y cobertura real; no incluir otro mes ni fingir actualización |
| CA04 | Membresía de pago mensual, anual, Reward, pase diario, tarifa desconocida | Solo tarifas KPI Sí en cierre anterior; KPI No, desconocidos y contradicciones excluidos; cierre faltante bloquea |
| CA05 | Activo, vencido vigente, fuente desactualizada | Activo excluido; vencido elegible; dato no confiable bloqueado |
| CA06 | Adeudo 0, positivo, negativo, nulo | A, B, revisión, revisión; A con IdSocio correcto y B sin liga |
| CA07 | Teléfono compartido, IdSocio faltante, supresión | Exclusión trazable; no cruzar ligas de pago |
| CA08 | Contactos 1–4, cinco lunes, nuevo socio último lunes | Secuencia por episodio según regla ratificada; no saltos ni cierre fuera de contexto |
| CA09 | Cambio de saldo y nuevo vencimiento | Nuevo segmento/episodio según regla; límite semanal preservado |
| CA10 | Doble ejecución, reinicio, concurrencia | Misma identidad de corte, sin duplicados ni doble reserva/envío |
| CA11 | Plantilla no aprobada, canal erróneo, cuota insuficiente | Cohorte bloqueada; no fallback silencioso |
| CA12 | SUBMITTED vs QUEUED vs timeout | Avance solo aceptación inequívoca; timeout requiere conciliación |
| CA13 | Sucursal falla, otras sanas | Aislamiento bajo dependencias y gates aprobados |
| CA14 | Flag OFF, usuario sin ACL, permiso de otra sucursal | Ningún envío/acción no autorizada |
| CA15 | Recuperación entre preview y envío | Excluir/cancelar mediante flujo gobernado; no enviar a activo |
| CA16 | Múltiples contactos antes de recuperación | Métricas sin doble conteo ni causalidad inventada |
| CA17 | Regresión de cobranza, worker, Track | Sin alteración de los flujos existentes ni bloqueo de workers web |

Pruebas focales por paquete; integración con PostgreSQL/migraciones si aplican; CI integral del alcance, revisión de seguridad y validación de preview con datos reales autorizados antes de piloto. Proveedor simulado para QA; no equivaler QA verde con validación real de envío.

## 12. Pendientes y decisiones que requieren ratificación

- Regla KPI aprobada: verificar existencia y cobertura del cierre anterior en Suite; excluir y reportar tarifas desconocidas/contradictorias. Resolver persistencia de IdSocio de Gasca y verificar identidad inequívoca para cada destinatario. No se han verificado los conteos productivos.
- Identificar el job exacto de **cobranza vencida** y decidir si una sucursal con cobranza en `REVIEW_REQUIRED` puede ejecutar churn con fuentes y destinatarios seguros; propuesta inicial: diferir la sucursal afectada, no detener las sanas. Confirmar frescura máxima y cobertura de datos exigida, especialmente si Gasca solo incluye vencimientos hasta el día anterior.
- Ratificar secuencia de §5: reinicio/retoma al cambiar segmento, quinto lunes y uso de cierre; regla conservadora mientras no se ratifique: no enviar una variante que no corresponda al contexto y no superar un contacto por lunes.
- Roster y canales autorizados, plantillas reales e IDs, variables, categoría aprobada, costo y piloto. Carga de plantillas mediante Suite aprobada como parte de preparación; IDs, canales, estado real y costo pendientes. No autoriza envíos.
- Confirmar regla de atribución, definición oficial de churn y ventana de seguimiento posterior al contacto; las métricas de ingreso y puntos dependen de ello.

## 13. Estado de entrega

Contrato v1.1.0 refactorizado a partir de v1.0.0 y la regla KPI aprobada; elaborado a partir de las decisiones de negocio de la conversación, encabezados y ejemplos inspeccionados del reporte Gasca y documentación de `main`. No incluye PII del XLSX. El contrato no acredita ejecución, carga, pruebas, merge, envío ni despliegue; reportar esos estados por separado. Ruta propuesta al versionar en el repositorio: `docs/operaciones/RECUPERACION_CHURN_MENSUAL_V1.md`.

## Apunte de implementación P1 (2026-11-30)

- El esquema local incorpora IdSocio a ambos modelos de vencidos y a su ingesta; migración `svchurn113026` pendiente de ejecutar.
- El preview usa IdSocio exacto contra el snapshot actual, además del resolver existente de identidad. Se excluye ID faltante, colisión de episodios del mismo socio, teléfono compartido, nombre faltante y teléfono en la lista negra existente. Los conteos son potenciales, no destinatarios autorizados; falta validar la frescura y cobertura por sucursal y los gates de envío.
- `RECUPERACION_CHURN_PLANTILLAS_V1.json` conserva las ocho cargas preparadas para el endpoint existente de Suite. Se propone categoría MARKETING y propósito REACTIVATION; se utiliza first_name cuando aplica y member_id para el sufijo de la liga. Se añade la frase fija «¡Te esperamos!» tras la liga en A1-A4 porque el validador de Suite exige texto fijo después del último campo. Son muestras sintéticas; no contienen IDs productivos. Cotejar roster/canales activos y registros existentes antes de cargar. Ninguna plantilla se ha registrado ni enviado al proveedor.



### Evidencia QA P1

- Cruce local de los XLSX de referencia: 34,779 filas activas con ID, 208 tarifas sin contradicciones, 15,281 filas vencidas con ID válido, 15,145 vencimientos del 1 al 29 de noviembre; 5,724 KPI Sí (4,208 sin adeudo y 1,516 con adeudo), 9,415 No y seis sin clasificar. Sin incluir un supuesto corte del día 30.
- Integración sintética del preview: consultas ORM reales sobre SQLite en memoria, aprobada; valida fuente canónica, exclusión por IdSocio incluso tras cambio de sucursal/PIN, lista negra, teléfonos ambiguos, adeudo y bloqueo de cobertura incompleta. En Windows se omitió exclusivamente el factory Linux por dependencia fcntl; no es prueba del factory ni de PostgreSQL.
- CI propuesto en `.github/workflows/monthly-churn-ci.yml`: PostgreSQL 16 efímero, pruebas de integración, regresión de ingesta y migración reversible. No ejecutado aún. Producción y registro iVentas no tocados.


### Checkpoint P2: secuencia y precheck de cohortes

- Nueva migración `churnseq113026` y ORM de historial, con unicidad de lunes e IdSocio y referencias a episodio/campaña/destinatario. No se escribe historial desde el preview.
- Secuencia conservadora: solo SUBMITTED avanza; un resultado pendiente o incierto de cualquier episodio impide nuevo contacto; se conserva la progresión independiente por segmento/episodio. LAST_MONDAY_V1 sigue siendo propuesta, seleccionable explícitamente en simulación, no una autorización.
- El preview semanal reutiliza los candidatos de P1 sin exponer IDs. Permite consultar conteos A1-A4/B1-B4 y precheck opcional de bindings mediante IDs configurados, canal emisor efectivo, carga gestionada y variables exactas; no acredita por sí solo contenido, certificación ni preflight final.
- Pendiente: escritor transaccional del historial enlazado a evidencia real de Campaign V2, freeze y despacho gobernado, dependencia exacta de cobranza, scheduler, panel y recuperación observada. No habilitar envíos ni interpretar el preview como ejecución real.


### Checkpoint P2: freeze, conciliación y seguridad de salida

- El importador de Campaign V2 admite un callback interno antes del commit; el freeze de churn enlaza campaña/destinatarios/episodios e historial en la misma transacción. Un conflicto de unicidad semanal revierte todo el freeze. No se expone endpoint ni se invoca desde el scheduler.
- Precheck de contenido: se compara el hash exacto del payload aprobado V1.1.0, además de variables y canal explícito; no se hardcodean IDs de catálogo. El preflight y estimación USD reutilizan Campaign V2, sin autorización, reserva ni enqueue automáticos.
- El conciliador solo avanza SUBMITTED con identidad de campaña, lote, plantilla, destinatarios y evidencia inequívoca de proveedor. No infiere NOT_SENT de un timeout ni de un error genérico; la prueba de no aceptación gobernada y recuperación derivada siguen pendientes.
- Gate común de salida bloquea explícitamente toda campaña churn (incluidos caminos manuales y de reintento) hasta implementar la autorización independiente, frescura de fuentes, dependencia y plazo del lunes.
- Hallazgo: `sync_socios_vencidos_daily` ingiere un día a la vez, por lo que no acredita el adeudo vigente de episodios anteriores del mes. Para el envío semanal hay que verificar una ingesta fresca del rango mensual (reutilizar `sync_socios_vencidos_period`), no asumir que el adeudo histórico sigue vigente. No se ha confirmado que cobranza vencida sea el job de rechazados; no acoplarlo por inferencia.

QA local: 17 comprobaciones aisladas aprobadas (reglas, integración SQLite, hashes exactos y guard de salida). El factory completo requiere Linux; se mantiene pendiente CI PostgreSQL de este checkpoint.


### P2: integracion operativa semanal (pendiente de validacion y activacion)

Se incorpora `reports.churn_mensual_iventas` al reports-scheduler y a Control de Automatizaciones. El trabajo no realiza HTTP a iVentas: usa el preflight, aprobacion, reserva, manifiesto, autorizacion y worker de Campaign V2. El modo default es OFF; PREVIEW refresca fuentes si hace falta, concilia evidencia y registra conteos sin crear campanas; SEND requiere configuracion explicita. No se ha activado ningun modo en produccion.

Configuracion compartida del scheduler y el worker (no incluir valores productivos en Git):

- CHURN_IVENTAS_MODE=OFF (PREVIEW o SEND solo con autorizacion)
- CHURN_IVENTAS_START_DATE: lunes de inicio
- CHURN_IVENTAS_DEPENDENCY=reports.cobranza_iventas_multibranch: ratificar la correspondencia con cobranza vencida antes de activar
- CHURN_IVENTAS_OPERATOR_ID: actor global autorizado
- CHURN_IVENTAS_BRANCH_KEYS: roster canonico explicito
- CHURN_IVENTAS_TEMPLATE_IDS: objeto JSON A1-A4/B1-B4 con IDs del catalogo aprobado
- CHURN_IVENTAS_CADENCE=LAST_MONDAY_V1: ratificar secuencia antes de activar
- CHURN_IVENTAS_MAX_SOURCE_AGE_MINUTES: propuesta 120, rango 15-240
- CHURN_IVENTAS_RUN_HOUR / CHURN_IVENTAS_RUN_MINUTE: referencia 09:00, no compromiso de envio. Lunes America/Tijuana, prioridad Track, sin ejecucion fuera del lunes.

Se espera evidencia terminal del mismo corte de cobranza; solo sucursales SUBMITTED siguen. Los datos mensuales deben cubrir el rango solicitado desde el dia 1 hasta el lunes y acreditar cada observacion reciente en cartera. El refresco de activos reutiliza la ingesta canonica existente. Exigir cero filas rechazadas y cobertura observada por sucursal es una politica conservadora; comprobar que Gasca entrega datos completos y frescos en el primer preview real (la mera presencia de una sucursal no demuestra exhaustividad).

El run STARTED tiene un bloqueo transaccional por fecha/modo; un crash despues de STARTED no reinicia automaticamente el run. Se preserva el control unico socio/lunes. El worker exige mandato independiente, fecha, actor, run, dependencia, fuentes, elegibilidad y plantilla exacta. El guard comun sigue bloqueando envio manual directo y reintentos. Un rechazo inequivoco reconocido por Campaign V2 no avanza secuencia; la incertidumbre se mantiene bloqueada.

Control de Automatizaciones muestra simulaciones separadas de aceptaciones, pendientes y revision, y socios pagados activos observados en un snapshot posterior a la aceptacion. No equivale a entrega, causalidad, recuperacion acumulada deduplicada ni puntos oficiales de churn. Pendientes: validar poblacion real, ocho plantillas por canal y definicion BI.


### Actualizacion operativa: captura de vencidos por ventanas de siete dias

La descarga mensual de Gasca produjo OOM del renderer Chromium en el servidor de 8 GiB. Se sustituye exclusivamente para churn por ventanas inclusivas disjuntas ancladas al dia 1 (1-7, 8-14, 15-21, 22-28 y 29-fin de corte). Se reutiliza el mismo orquestador, parser y repositorio, sin migracion ni servicio nuevo. Se descarga secuencialmente y se omiten ventanas ya vigentes y verificadas; ante fallo se detiene antes de planear envios. Cada ventana requiere captura del mismo dia, edad maxima configurada, filas validas positivas, cero rechazadas y correspondencia exacta con las ultimas observaciones de cartera dentro del rango. Una ventana vacia, desplazamiento de fechas, recaptura superpuesta o cobertura incompleta bloquean, no se deducen datos. Los IDs ordenados de todas las ventanas quedan congelados en la evidencia y se verifican otra vez antes del despacho; un cambio de snapshot activo tambien bloquea. La cobertura por sucursal sigue siendo una comprobacion conservadora de presencia, no certificacion de completitud.

CLI manual (solo Warehouse, no campanas): python -m scripts.refresh_monthly_churn_sources --date-to YYYY-MM-DD. Ejecutar para el dia local actual y sin descargas Gasca concurrentes; respeta el limite de frescura de 120 minutos por defecto. Simulacion de solo lectura: python -m scripts.preview_monthly_churn --date-to YYYY-MM-DD --sequence-preview --fresh-expired. Ambos admiten --max-age-minutes 15-240; no cambiar la configuracion productiva sin autorizacion. La viabilidad del volumen de siete dias y los limites reales de fecha deben comprobarse con Gasca antes de activar. No se activa el modo SEND.


### Compensacion de rango civil Gasca exclusiva de churn

Evidencia productiva 2026-11-30: solicitar 1-7 nov devolvio 31 oct-6 nov
(snapshot 165, 2063 filas, 136 fuera de rango); solicitar 2-8 nov devolvio
1-7 nov (2210 filas), y solicitar 30 nov-1 dic devolvio 29-30 nov (2615
filas, 1961 del 30). Solo el trigger churn_monthly_refresh desplaza ambos
campos del formulario un dia hacia delante, con lectura de los valores
antes de generar. El rango civil sigue limitado a siete dias y no puede
terminar despues de hoy. El ultimo dia civil permite solicitar manana
al proveedor, no capturar datos de manana. Warehouse conserva rango civil,
fechas de socios intactas y audit UPLOAD con ambos rangos, offset y origen.
El ingestor bloquea cualquier fila fuera de rango antes de persistir,
conservando RAW para investigar. El gate de frescura exige evidencia
correcta; snapshots previos sin ella no se reutilizan. Los demas reportes
y triggers mantienen su comportamiento. La correccion depende del
comportamiento observado de Gasca; validar cada captura real antes de SEND.


### Identidad de cartera con IdSocio

Incidente snapshot 168 (15-21 nov): 3136 filas validas y 3135 episodios.
Dos personas de CARROUSEL TJ compartian sucursal, PIN y fecha 19-nov,
pero tenian IdSocio, tarifa y telefono diferentes. No son duplicados.
Nueva unicidad parcial: sucursal + IdSocio + fecha si hay IdSocio;
sucursal + PIN + fecha solo si IdSocio es NULL. No se promueven filas
legacy por PIN, ni se borra o reasigna un PK o FK. El PIN es mutable
para episodios identificados; una observacion sin ID nunca borra un ID
verificado. Las filas legacy pueden coexistir con las identificadas.
Para evitar atribuciones falsas, la seleccion operativa de Reactivacion,
Audience V2 y Contact Center excluye legacy si existe una identidad
conocida con la misma sucursal/PIN (cualquier fecha); permanece en
historico. La consulta de estado para una referencia legacy existente
devuelve AMBIGUOUS si comparte ese PIN con identidad conocida. Para un
IdSocio conocido se busca el ID exacto en el snapshot activo, incluso
con otro PIN/sucursal; coincidencias de otro ID no confirman recuperacion.
Contact Center conserva su verificacion historica y rechaza un ID
incompatible. No se reinterpreta evidencia congelada ni se corrigen
historicos ya sobrescritos: requieren fuentes verificables.

Migracion svid113026episode, desde churnseq113026. Revisar antes de
desplegar: HEAD y revision, respaldo, conteo de claves duplicadas por
(sucursal_key,id_socio,fecha_vencimiento_date) con id_socio no nulo.
Si hay duplicados preexistentes, detener y reconciliar individualmente;
no borrar ni fusionar automaticamente. Ventana de mantenimiento para
actualizar juntos los procesos que escriben/leen cartera y despachan
campanas (no dejar workers viejos con la restriccion relajada).
La DDL tiene lock_timeout de 10 s; downgrade rechaza perdida de datos.
No se necesita reescribir snapshot 168: volver a capturar la ventana
15-21 con el nuevo repositorio y verificar los cinco rangos.
Churn sigue OFF hasta validar y autorizar.


QA local con pytest 8.3.5 aislado y SQLite: runner de Windows evita la
factory Linux, pero usa ORM y servicios reales. El archivo antiguo
test_marketing_reactivation_service.py dio 14 aprobadas y 5 fallidas
tambien al ejecutar el mismo harness sobre origin/main 178c6e25:
work_pending, derived_status, dos variantes page_phone_duplicate y
summary_streams. Son fallos preexistentes y no se corrigen en este
paquete; el archivo no formaba parte del CI de churn y no se incorpora.
Se incorpora el contrato SQL de candidatos, resolucion de estado,
audience, pagos Contact Center, y las pruebas de campanas de reactivacion.
La DDL y sus guardas se validan en CI PostgreSQL aislado.


### Ajuste aprobado de clasificacion KPI (noviembre 2026)

La simulacion del 30-nov identifico 1001 episodios sin clasificar.
El snapshot canonico actual 168 contiene seis tarifas KPI SI (997
episodios) y una KPI NO (1 episodio) ausentes del cierre 56. Tres
episodios siguen sin clasificacion. El aumento de 997 es un techo,
no una cantidad elegible: se vuelven a aplicar todos los filtros.

Se modifica exclusivamente la regla de clasificacion de la seccion 4:
el cierre canonico exacto sigue siendo obligatorio y primario. Para
tarifas ausentes, usar el snapshot canonico exacto del dia actual
solo si ambos snapshots tienen cero rechazos y sus conteos coinciden.
Si ambas fuentes discrepan, o una tarifa tiene dato invalido/mezcla,
clasificar CONFLICT; nunca promover un NO o conflicto previo a SI.
Si el cierre falta, no sustituirlo. No inferir por nombre ni usar
catalogos manuales. Si hay rechazos, deshabilitar el fallback (las
clasificaciones contradictorias observadas siguen bloqueadas).

La simulacion expone conteos KPI por procedencia antes de los demas
filtros. Se conserva la evidencia determinista en sources:
kpi_classification.policy, fallback_allowed, classification_sha256,
tariffs_by_source, current_day_tariffs y cross_source_conflicts,
junto a los IDs y fechas de los dos snapshots ya existentes. La
huella incluye clave normalizada, estado y procedencia por tarifa.
El audit del run y el freeze reutilizan sources. El worker recalcula
el mismo selector y bloquea cualquier cambio o ausencia de evidencia
KPI_CLASSIFICATION_CHANGED. Sin cambios de esquema, permisos, etapas,
dependencia, fuentes de vencidos, ni activacion de SEND.


### Conciliacion de pies de reporte de Socios Activos (1-dic-2026)

El fallback quedo bloqueado por un rechazo en cada snapshot: 56
(34231 filas validas) y 168 (34615). En ambos RAW verificados por
SHA-256 se confirmo una sola celda ocupada con Reporte generado,
sin datos de socio. El parser de activos ignora solo filas totalmente
vacias o un pie independiente; filas parciales o con otras celdas
ocupadas se procesan por las validaciones normales. Se informa
ignored_non_business_rows sin alterar el invariante detectadas =
validas + rechazadas. No se relajan los gates KPI o de frescura.

La utilidad de operador es de solo lectura por defecto:
python -m scripts.ops.reconcile_socios_activos_footer --snapshot-id 56 --snapshot-id 168
Requiere RAW verificable, snapshot diario canonico, mismas fechas,
conteos exactos, cero rechazos reales y equivalencia de todos los
campos normalizados de cada fila persistida con el RAW. Solo tras
autorizacion, agregar --apply: transaccion unica, actualiza conteos
detectados/rechazados y updated_at, conserva IDs, fechas y filas,
registra ACTIVOS_FOOTER_RECONCILED con SHA y antes/despues, usa el
actor interno Warehouse configurado. Idempotente y sin cambios si
alguna comprobacion falla. No reemplaza datos historicos faltantes.
No ejecutar preview noviembre con frescura del dia 1-dic; el
cierre 168 sera referencia KPI para el nuevo mes.
