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

// Round-trip through ExcelJS to verify actual serialized styles and values.
const ts = require('typescript');
const { Workbook } = require('exceljs');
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
async function testStockExport() {
  const workbook = await exportModule.exports.buildSystemStockWorkbook(
    report,
    row => ({ SHORTAGE: 'Desabasto', SUFFICIENT: 'Suficiente', NO_CAPTURE: 'Sin captura' })[row.status],
    row => row.alert_status === 'SENT' ? 'Enviado' : 'Sin registro',
  );
  const saved = new Workbook();
  await saved.xlsx.load(await workbook.xlsx.writeBuffer());
  assert(saved.worksheets.map(s => s.name).join(',') === 'Existencias,Resumen', 'Deben existir las dos hojas.');
  const detail = saved.getWorksheet('Existencias');
  const summary = saved.getWorksheet('Resumen');
  assert(detail.rowCount === 7, 'Debe incluir todas las filas del corte.');
  assert(detail.getCell('A5').value === report.business_date && detail.getCell('C5').value === 0
    && detail.getCell('E5').value === 2 && detail.getCell('F5').value === 1 && detail.getCell('J5').value === 1199,
    'Debe preservar fecha, ceros, faltantes y registro.');
  assert(detail.getCell('G6').value === 0 && [3,4,5,6,7,10].every(col => detail.getCell(7,col).value === null)
    && detail.getCell('H7').value === 'Sin captura', 'Sin captura debe conservar celdas vacías.');
  assert(summary.getCell('B12').value === 3 && summary.getCell('B9').value === 1,
    'El resumen debe conservar los totales.');
  assert(detail.autoFilter === 'A4:J7', 'El detalle debe tener autofiltro.');
  assert(detail.views[0].state === 'frozen' && detail.views[0].ySplit === 4
    && detail.views[0].xSplit === 2 && detail.views[0].showGridLines === false, 'Encabezados y sucursal fijos.');
  assert(detail.getCell('A1').font.bold && detail.getCell('A2').fill.fgColor.argb === 'FFE87524'
    && detail.getCell('A4').font.bold, 'Título y encabezados con identidad visual.');
  assert(detail.getCell('C5').fill.fgColor.argb === 'FFFDE8E7'
    && detail.getCell('C6').fill.fgColor.argb === 'FFE4F3E9'
    && detail.getCell('H7').fill.fgColor.argb === 'FFE9EDF2', 'Colores semánticos persistidos.');
  assert(summary.getCell('B12').font.bold && summary.getCell('B12').fill.fgColor.argb === 'FFFDE8E7',
    'El resumen debe destacar las unidades faltantes.');
  process.stdout.write('System Daily Check M3 UI contract tests passed.\n');
}
testStockExport().catch(error => { console.error(error); process.exitCode = 1; });
