import * as XLSX from 'xlsx';

import type { SystemStockReport, SystemStockValues } from './system-daily-check-bi.models';

export function buildSystemStockWorkbook(
  report: SystemStockReport,
  statusLabel: (row: SystemStockValues) => string,
  alertLabel: (row: SystemStockValues) => string,
): XLSX.WorkBook {
  const detail = XLSX.utils.aoa_to_sheet([
    ['Corte', 'Sucursal', 'Lectores', 'Gomas', 'Faltantes lectores',
      'Faltantes gomas', 'Faltantes totales', 'Estado', 'Alerta correo', 'Registro'],
    ...report.rows.map(row => [
      report.business_date, row.sucursal, row.fingerprint_reader_stock,
      row.keyboard_rubber_stock, row.fingerprint_reader_missing,
      row.keyboard_rubber_missing, row.missing_units,
      statusLabel(row), alertLabel(row), row.check_id,
    ]),
  ]);
  detail['!cols'] = [12, 28, 12, 12, 20, 18, 18, 16, 20, 12]
    .map(wch => ({ wch }));
  if (detail['!ref']) detail['!autofilter'] = { ref: detail['!ref'] };

  const summary = XLSX.utils.aoa_to_sheet([
    ['Indicador', 'Valor'],
    ['Corte', report.business_date],
    ['Sucursales esperadas', report.summary.expected],
    ['Stock suficiente', report.summary.sufficient],
    ['Con desabasto', report.summary.shortage],
    ['Sin captura', report.summary.no_capture],
    ['Lectores faltantes', report.summary.fingerprint_reader_missing],
    ['Gomas faltantes', report.summary.keyboard_rubber_missing],
    ['Unidades faltantes', report.summary.missing_units],
    ['Mínimo por insumo', report.minimum_stock],
  ]);
  summary['!cols'] = [{ wch: 28 }, { wch: 18 }];
  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, detail, 'Existencias');
  XLSX.utils.book_append_sheet(workbook, summary, 'Resumen');
  return workbook;
}
