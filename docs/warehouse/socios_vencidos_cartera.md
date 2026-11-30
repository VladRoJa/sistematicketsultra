# Cartera histórica de Socios Vencidos

Socios Vencidos usa retención estructurada: el archivo fuente se elimina tras
una ingesta estructurada exitosa porque PostgreSQL constituye la fuente
histórica operativa del dominio.

Esta es una excepción exclusiva de `report_type_key=socios_vencidos`. Los
demás reportes Warehouse conservan la política general `raw first, structured
later`.

Cada fila de `socios_vencidos_cartera` representa un episodio identificado
por `(sucursal_key, pin, fecha_vencimiento_date)`. Un nuevo vencimiento del
mismo socio en otra fecha es otro episodio y no reemplaza el histórico.

El flujo operativo es:

1. Gasca descarga el XLSX temporal.
2. Warehouse conserva metadata y hash del upload.
3. El parser existente valida y normaliza las filas.
4. El repositorio crea el batch `SociosVencidosSnapshotORM` y hace upsert de
   cartera en una sola transacción.
5. Después del commit se elimina el XLSX y se registra
   `source_file_deleted_at`.

Un error de parsing o base de datos conserva el archivo. Un error de cleanup
no revierte datos committed y se reporta como `cleanup_warning`.

Los snapshots y filas snapshot anteriores permanecen para auditoría y
regresión. El seed `backend/scripts/seed_socios_vencidos_cartera.py` permite
poblar cartera de forma idempotente desde esas filas. El backfill mensual y
el sync diario reutilizan el orquestador, runner, upload, parser e ingestor
Gasca existentes; no implementan login ni scraper alternos.

## IdSocio de Gasca

El layout hist?rico y el layout actualizado con `IdSocio` al final son
compatibles. El identificador se conserva como texto decimal positivo en
`socios_vencidos_snapshot_rows.id_socio` y `socios_vencidos_cartera.id_socio`.
Ambas columnas son opcionales e indexadas, sin unicidad por socio.
No se sustituye por el PIN, ni se altera la clave hist?rica del episodio.
Los reportes sin identificador o con valor inv?lido lo conservan como NULL;
el layout nuevo registra el conteo de IDs faltantes o inv?lidos. Se mantiene
el hash hist?rico cuando no existe IdSocio y se incluye el ID cuando existe.
El upsert conserva la regla de ?ltima observaci?n, incluyendo NULL cuando
la ?ltima observaci?n no acredita el identificador.

La migraci?n no rellena datos hist?ricos ni modifica episodios. Tras un
despliegue autorizado, los cortes nuevos lo capturan; para recuperar IDs de
episodios anteriores se requiere una nueva observaci?n verificable del
reporte Gasca (no deducir a partir de PIN, nombre o tel?fono).


## Filas informativas del XLSX

El parser excluye filas completamente vacias y pies de generacion de Gasca
con un unico campo poblado que comienza con "Reporte generado:". Revisa
todas las columnas, incluido IdSocio y el ordinal; una fila parcialmente
poblada no se descarta por contener ese texto. Las filas informativas se
contabilizan por separado en data_quality_counts.ignored_non_business_rows
y en el log de ingestion. row_count_detected conserva la identidad
row_count_valid + row_count_rejected y solo representa filas de negocio.
Los errores reales de negocio siguen siendo rechazos y bloquean churn.
No se reescriben snapshots historicos.
