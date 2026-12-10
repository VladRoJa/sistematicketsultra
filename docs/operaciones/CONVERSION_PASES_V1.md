# Conversión de pases de cortesía y recorrido V1

## Contrato
- Martes 10:00 America/Tijuana; primer martes: universo histórico desde el primer mes completo configurado. Restantes: nuevos visitantes desde primer martes y segundo seguimiento de contactados este mes.
- PASE 1 DIAS GRATIS / PASE 2 DIAS GRATIS / PASE RECORRIDO, total cero, sin cancelación. Identidad MX10 global; asignación a última visita; empate entre clubes excluido.
- Se excluye activo, compra de nuevo socio a partir de primera visita registrada, blacklist, falta de autorización, máximo dos contactos aceptados por mes y separación mínima siete días (incluso entre meses). Historial de campañas manuales de diciembre y plantilla permanente, basado en request snapshot y SUBMITTED con referencia/fecha; no equivale a entrega. Evidencia desconocida o no conciliada bloquea.
- Cobertura histórica no se infiere: mes sin cierre completo o con sucursal sin evidencia bloquea. Antes de SEND verificar desde qué mes las fuentes tienen cobertura real; aperturas históricas requieren evidencia, no exclusión silenciosa.
- Identidad telefónica, no deduplicación de personas con diferentes teléfonos. El histórico externo al sistema no se presume completo; la declaración HISTORY_ATTESTED exige conciliación por la organización antes de activar.
- Plantilla permanente exacta conversion_pases_v1 (MARKETING / NEW_SALE, branch, botón Quiero detalles), sin mes fijo. Usar template_payload() del servicio para registrar por el uploader existente. No se registra ni envía por este cambio.
- PREVIEW no genera campañas, solo agregados y auditoría; sin fuente de autorización muestra potencial no autorizado.
- SEND crea mandato inmutable por martes; preflight de todas las cohortes y capacidad acumulada, presupuesto USD; congela con importador existente, encola con despacho gobernado. Revalida fuentes, opt-outs, autorización, teléfono y límite bajo la admisión de contactos. Si se interrumpe después del mandato no se recrea ni reintenta automáticamente. El worker requiere claim real y mandato, incluso si se intenta envío desde una ruta manual.
- La aprobación de canales se verifica contra registro de carga y fingerprint exacto, no solo por nombre. SEND exige snapshot canónico de activos del mismo martes, capturado hasta 4 horas antes. Cualquier cambio de fuentes obliga a revisar, no modificar un freeze. La compra posterior se cruza al último corte cerrado, no se promete captura en tiempo real.
- Solo cuenta el historial verificable de estas plantillas y prefijo de campañas; usos externos o nombres históricos diferentes requieren conciliación antes de habilitar HISTORY_ATTESTED.

## Configuración (OFF por defecto, no activar mediante este documento)

    PASS_CONVERSION_IVENTAS_MODE=OFF
    PASS_CONVERSION_RUN_HOUR=10
    PASS_CONVERSION_RUN_MINUTE=0
    PASS_CONVERSION_HISTORY_START=<primer mes completo validado, AAAA-MM-01>
    PASS_CONVERSION_OPERATOR_ID=<operador global autorizado>
    PASS_CONVERSION_START_DATE=<martes de inicio aprobado>
    PASS_CONVERSION_SEND_ENABLED=false
    PASS_CONVERSION_HISTORY_ATTESTED=false
    PASS_CONVERSION_MAX_RUN_USD=<presupuesto por corrida autorizado>
    PASS_CONVERSION_AUTHORIZATION_FILE=<ruta de solo lectura dentro de ambos contenedores>

SEND exige también los cuatro flags existentes de Campaign V2; no altera flags de otros jobs. La fuente de autorización debe provenir de un proceso corporativo real de consentimiento vigente; no fabricar registros ni generar a partir de teléfonos de GASCA. El contrato JSON espera version PASS_CONVERSION_AUTHORIZATION_V1, source_ref no vacío, as_of, valid_through y authorizations (cada entrada: phone MX10, evidence_ref, status AUTHORIZED/REVOKED, authorized_on y expires_on para autorizados). Fechas ISO. Archivo máximo 5 MB, duplicados o formato inválido bloquean. Excluidos y expirados no se envían. Mantenerlo actualizado por proceso autorizado, montado fuera de uploads públicos y repo, solo lectura para reports-scheduler y campaign-v2-dispatch-worker. Configurar montaje mediante override operativo revisado, no hay ruta obligatoria nueva en compose base. No copiar teléfonos al audit ni logs.

## Validación
Pruebas focales test_marketing_pass_conversion_*.py, regresión scheduler/retención/churn y Campaign V2 por CI. Validar con PostgreSQL de pruebas, después PREVIEW real autorizado y revisar cobertura, historial, presupuesto y plantilla. Separar aceptación del proveedor de entrega/lectura. Medición causal de conversiones comerciales no se habilita por este paquete (EXCEL_IMPORT no se considera atribución directa genérica).


## Declaraci?n corporativa de contratos GASCA (alternativa expl?cita)
El modo por defecto contin?a siendo INDIVIDUAL_FILE. Cuando la organizaci?n confirme que todos los pases elegibles del per?odo cuentan con autorizaci?n de contacto comercial en el contrato GASCA y que las revocaciones se sincronizan con la blacklist Suite, se puede configurar en ambos workers:

    PASS_CONVERSION_CONTACT_POLICY=GASCA_PASS_CONTRACT_ATTESTED
    PASS_CONVERSION_CONTRACT_ATTESTED=true
    PASS_CONVERSION_CONTRACT_REFERENCE=<referencia de autorizaci?n corporativa sin PII>

No configurar simult?neamente PASS_CONVERSION_AUTHORIZATION_FILE. La declaraci?n no acredita verificaci?n individual: se registra contact_policy e individual_consent_verified=false en el mandato, junto con la referencia y digest de configuraci?n. El universo sigue restringido a pases elegibles de snapshots can?nicos, se congela por digest y el worker revalida fuente, declaraci?n, blacklist, historial, presupuesto y permisos. Ante retiro de la declaraci?n, cambio de referencia o revocaci?n, se bloquea el despacho. Si existen visitantes sin autorizaci?n contractual o revocaciones no reflejadas, no utilizar este modo; usar fuente individual. El contenido aprobado de la plantilla no cambia. No se leen ni env?an datos del contrato.
