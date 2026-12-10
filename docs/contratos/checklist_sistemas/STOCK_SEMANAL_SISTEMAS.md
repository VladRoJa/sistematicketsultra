# Stock semanal de Sistemas

- La captura se habilita con \`SYSTEM_DAILY_CHECK_MONDAY_STOCK_ENABLED=true\` en el entorno del backend (OFF por defecto).
- Aplicar primero la migración \`sysstock121026\` mediante el flujo Alembic existente.
- El lunes se determina en America/Tijuana. Ambos conteos son obligatorios, enteros y no negativos.
- Mínimo: 2 por insumo; un correo por checklist de sucursal a coordinadorsoporte@ultragimnasios.com.
- El registro se confirma antes de enviar el aviso; los estados PENDING, SENT, FAILED y UNCERTAIN permiten identificar resultados.
- No hay reenvío automático: revisar los estados FAILED, UNCERTAIN o PENDING antes de reenviar manualmente para evitar duplicados.
- El stock no cambia las 14 preguntas operativas ni su BI histórico.
- Para deshabilitar la captura, regresar el flag a false y recrear el backend; no se requiere borrar las columnas.

## Vista temporal de validacion

- SYSTEM_DAILY_CHECK_STOCK_PREVIEW_ENABLED=true habilita la vista de prueba al iniciar sesion exclusivamente a SISTEMAS y ADMICORP. El valor por defecto es false.
- Se simula un lunes incluso en otros dias, sin guardar respuestas, evidencias ni enviar correo. El flujo de captura real de GERENTE no cambia.
- No mostrar mas se recuerda por cuenta en el navegador al cerrar o finalizar la prueba; en otro navegador puede volver a aparecer.
- Desactivar el flag de preview al terminar la validacion. El flag operativo de stock semanal es independiente.
