const fs = require('node:fs');
const path = require('node:path');

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(
  path.join(
    root,
    'src/app/system-daily-check-bi/system-daily-check-bi.component.html',
  ),
  'utf8',
);
const css = fs.readFileSync(
  path.join(
    root,
    'src/app/system-daily-check-bi/system-daily-check-bi.component.css',
  ),
  'utf8',
);

for (const marker of [
  'Esperados hoy',
  'Completados',
  'Pendientes',
  'Operación normal',
  'Falla menor',
  'Afectación operativa',
  'Matriz por sucursal',
  'Incidencias y Soporte',
  'Historial de checklists',
  'El piloto aún no tiene sucursales esperadas',
  'Drill-down exacto',
]) {
  assert(
    html.includes(marker),
    `Falta marcador funcional: ${marker}`,
  );
}

assert(
  html.includes('(click)="openTodayPending()"'),
  'Pendientes debe abrir drill-down.',
);
assert(
  html.includes('(click)="openSupportIssues(true)"')
    && html.includes('(click)="openSupportIssues(false)"'),
  'Reportadas/no reportadas deben bajar a incidencias fuente.',
);
assert(
  html.includes('(click)="openDetail(item.id)"'),
  'Historial debe abrir el checklist fuente.',
);
assert(
  html.includes('row.cells[group.key]?.label'),
  'La matriz debe mostrar texto semántico además del color.',
);
assert(
  html.includes('aria-label="Leyenda del semáforo"'),
  'La matriz debe tener leyenda accesible.',
);
assert(
  (html.match(/aria-modal="true"/g) || []).length >= 4,
  'Los drill-downs deben usar modales accesibles.',
);
assert(
  css.includes('@media (max-width: 680px)'),
  'Debe existir breakpoint móvil explícito.',
);
assert(
  /\.systems-branch-card__cells\s*\{[\s\S]*?grid-template-columns:\s*repeat\(2,/m.test(
    css,
  ),
  'La matriz debe colapsar a dos columnas en móvil.',
);
assert(
  !/\.systems-branch-matrix\s*\{[^}]*overflow-x\s*:/m.test(css),
  'La matriz no debe depender de scroll horizontal.',
);

assert(
  html.includes('(click)="exportStockExcel()"')
    && html.includes('[disabled]="!canExportStockExcel"')
    && html.includes('stockExportError'),
  'La exportación semanal debe estar vinculada al corte cargado y mostrar errores.',
);

// Round-trip the real workbook through XLSX, without Angular or production data.
const ts = require('typescript');
const XLSX = require('xlsx');
const exportSource = fs.readFileSync(
  path.join(root, 'src/app/system-daily-check-bi/system-stock-export.ts'), 'utf8',
);
const compiled = ts.transpileModule(exportSource, {
  compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS },
}).outputText;
const exportModule = { exports: {} };
new Function('require', 'exports', compiled)(require, exportModule.exports);
const report = {
  business_date: '2026-12-14',
  minimum_stock: 2,
  summary: { expected: 3, sufficient: 1, shortage: 1, no_capture: 1,
    missing_units: 3, fingerprint_reader_missing: 2, keyboard_rubber_missing: 1 },
  rows: [
    { sucursal: 'Insurgentes', fingerprint_reader_stock: 0, keyboard_rubber_stock: 1,
      fingerprint_reader_missing: 2, keyboard_rubber_missing: 1, missing_units: 3,
      status: 'SHORTAGE', alert_status: 'SENT', check_id: 1199 },
    { sucursal: 'Suficiente', fingerprint_reader_stock: 2, keyboard_rubber_stock: 4,
      fingerprint_reader_missing: 0, keyboard_rubber_missing: 0, missing_units: 0,
      status: 'SUFFICIENT', alert_status: null, check_id: 1200 },
    { sucursal: 'Sin captura', fingerprint_reader_stock: null, keyboard_rubber_stock: null,
      fingerprint_reader_missing: null, keyboard_rubber_missing: null, missing_units: null,
      status: 'NO_CAPTURE', alert_status: null, check_id: null },
  ],
};
const workbook = exportModule.exports.buildSystemStockWorkbook(
  report,
  row => ({ SHORTAGE: 'Desabasto', SUFFICIENT: 'Suficiente', NO_CAPTURE: 'Sin captura' })[row.status],
  row => row.alert_status === 'SENT' ? 'Enviado' : 'Sin registro',
);
const saved = XLSX.read(XLSX.write(workbook, { type: 'buffer', bookType: 'xlsx' }), { type: 'buffer' });
assert(saved.SheetNames.join(',') === 'Existencias,Resumen', 'Deben existir las dos hojas.');
const detailRows = XLSX.utils.sheet_to_json(saved.Sheets.Existencias, { header: 1, defval: null });
assert(detailRows.length === 4, 'Debe incluir todas las filas del corte.');
assert(detailRows[1][0] === report.business_date && detailRows[1][2] === 0
  && detailRows[1][4] === 2 && detailRows[1][5] === 1 && detailRows[1][9] === 1199,
  'Debe preservar la fecha, los ceros reales, faltantes y registro numéricos.');
assert(detailRows[2][6] === 0 && detailRows[3].slice(2, 7).every(value => value === null)
  && detailRows[3][9] === null && detailRows[3][7] === 'Sin captura',
  'Sin captura debe conservar celdas vacías y distinguirse de cero.');
const summaryRows = XLSX.utils.sheet_to_json(saved.Sheets.Resumen, { header: 1 });
assert(summaryRows.find(row => row[0] === 'Unidades faltantes')[1] === 3
  && summaryRows.find(row => row[0] === 'Sin captura')[1] === 1,
  'El resumen debe conservar los totales del servidor.');
assert(saved.Sheets.Existencias['!autofilter'].ref === 'A1:J4', 'El detalle debe tener autofiltro.');

process.stdout.write(
  'System Daily Check M3 UI contract tests passed.\n',
);
