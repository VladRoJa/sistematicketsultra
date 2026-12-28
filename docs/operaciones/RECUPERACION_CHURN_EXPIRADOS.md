# Recuperación de churn sin intento de envío

La recuperación es explícita, solo el mismo lunes de negocio, con CHURN SEND y pausas ENFORCE. No modifica ni reautoriza la audiencia original. Cierra su job con evidencia de no intento, deriva una campaña con datos nuevos, transfiere la reserva semanal única y deja en el audit log los IDs original/nuevo. Los excluidos quedan NOT_SENT. El worker valida las fuentes y el audit de recuperación antes del HTTP.

Desde el contenedor reports-scheduler, tras refrescar fuentes y desplegar los servicios actualizados:

```bash
python -m app.services.marketing_churn_recovery --campaign-ids 2167 2168
```

La vista previa no escribe ni envía. Muestra conteos y un digest. Revisar cada exclusión y aprobar el paquete:

```bash
python -m app.services.marketing_churn_recovery --campaign-ids 2167 2168 --execute --expected-digest DIGEST_DE_PREVIEW
```

Ejecuta una campaña a la vez y espera aceptación y conciliación. Se detiene si cambian fuentes, público, autorización, contrato pausado, cola o resultado. Las autorizaciones antiguas tienen que haber vencido (incluida una reautorización fallida). No ejecutar dos recuperaciones simultáneas. Si se interrumpe, **no repetir el paquete completo**: revisar el audit, campañas derivadas y jobs ya creados, y recalcular solo originales pendientes. Una campaña derivada congelada pero no encolada requiere revisión operativa; no se vuelve a congelar ni se reenvía automáticamente. No pasar IDs derivados como originales. No se desactiva ningún control.

El worker no espera cinco segundos si acaba de procesar un job; conserva el intervalo de espera cuando no hay trabajo o el ciclo falla. Los bloqueos gobernados de churn conocidos quedan anotados como códigos fijos, nunca como texto de excepciones arbitrario.
