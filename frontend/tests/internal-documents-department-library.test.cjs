'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const { of, Subject, throwError } = require('rxjs');
const source = fs.readFileSync(path.join(__dirname, '../src/app/internal-documents/pages/internal-documents-home/internal-documents-home.component.ts'), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS, experimentalDecorators: true } }).outputText;
const mod = { exports: {} };
new Function('require', 'module', 'exports', compiled)(name => name === '@angular/core' ? { Component: () => cls => cls } : {}, mod, mod.exports);
const Component = mod.exports.InternalDocumentsHomeComponent;
function setup() {
  const requests = [];
  const updates = [];
  const service = {
    listDocuments: filters => { requests.push(filters); return of({
      items: [], total: 0, total_pages: 0,
      ...(filters.include_department_counts ? {department_counts: [{department_id: 7, count: 3}, {department_id: null, count: 2}]} : {}),
    }); },
    updateDocument: (id, payload) => { updates.push({id, payload}); return of({ item: {id, owner_department_id: payload.owner_department_id}, message: 'Actualizado' }); },
  };
  const component = new Component(service, {}, { obtenerDepartamentos: () => of({departamentos: [{id: 7, nombre: 'Sistemas'}, {id: 5, nombre: 'Recursos Humanos'}]}) });
  component.loadDepartments();
  return { component, service, requests, updates };
}
test('catalogue is dynamic, department selection resets pagination and requests all dates', () => {
  const {component: c, requests} = setup();
  assert.deepEqual(c.departments.map(d => d.id), [5,7]);
  assert.equal(c.filters.period, 'all');
  c.filters.page = 8; c.filters.q = 'old'; c.filters.category_id = 4;
  c.selectDepartment(7);
  assert.equal(c.activeDepartmentName, 'Sistemas');
  assert.equal(requests.at(-1).owner_department_id, 7);
  assert.equal(requests.at(-1).page, 1);
  assert.equal(requests.at(-1).q, '');
  assert.equal(requests.at(-1).category_id, null);
  assert.equal(requests.at(-1).period, 'all');
  assert.equal(requests.at(-1).offset, 0);
  c.selectDepartment(null);
  assert.equal(requests.at(-1).owner_department_id, null);
});
test('types and search can refine a department; clear returns to full catalogue', () => {
  const {component: c, requests} = setup();
  c.categories = [{id: 9, key: 'manuales', name: 'Manuales'}];
  c.selectDepartment(7);
  c.setDiscoveryMode('types');
  c.applyDiscoveryCard(c.discoveryCards[0]);
  assert.equal(requests.at(-1).owner_department_id, 7);
  assert.equal(requests.at(-1).category_id, 9);
  c.filters.q = 'impresora'; c.applyFilters();
  assert.equal(requests.at(-1).q, 'impresora');
  c.clearFilters();
  assert.equal(requests.at(-1).owner_department_id, null);
  assert.equal(requests.at(-1).period, 'all');
});
test('create context and audited classification use existing owner field and capability', () => {
  const {component: c, updates} = setup();
  c.canManage = true;
  c.selectDepartment(7);
  c.toggleCreatePanel();
  assert.equal(c.form.owner_department_id, 7);
  const doc = {id: 12, owner_department_id: null, owner_user_id: 3, status: 'PUBLICADO', capabilities: {can_edit: true}};
  c.selectedDocument = doc;
  c.departmentEditId = 5;
  assert.equal(c.canSaveDocumentDepartment(doc), true);
  c.saveDocumentDepartment(doc);
  assert.deepEqual(updates, [{id: 12, payload: {owner_department_id: 5}}]);
  assert.equal(c.selectedDocument, null);
  c.canManage = false;
  c.departmentEditId = 7;
  c.saveDocumentDepartment(doc);
  assert.equal(updates.length, 1);
});
test('catalogue failure keeps global library available', () => {
  const {component: c, requests} = setup();
  c.departamentoService = {obtenerDepartamentos: () => throwError(() => Error('offline'))};
  c.loadDepartments();
  assert.equal(c.departmentsError, true);
  c.selectDepartment(null);
  assert.equal(requests.at(-1).owner_department_id, null);
});
test('late list response cannot overwrite another department', () => {
  const {component: c, service} = setup();
  const first = new Subject(), second = new Subject();
  service.listDocuments = f => f.owner_department_id === 7 ? first : second;
  c.selectDepartment(7); c.selectDepartment(5);
  second.next({items: [], total: 0, total_pages: 0});
  first.next({items: [], total: 100, total_pages: 4});
  assert.equal(c.total, 0);
  assert.equal(c.activeDepartmentName, 'Recursos Humanos');
});

test('selector uses global authorized counts, not current page or all catalogue entries', () => {
  const {component: c, requests} = setup();
  c.loadDepartmentCounts();
  assert.deepEqual(c.visibleDepartments.map(d => d.id), [7]);
  assert.equal(c.getDepartmentCount(7), 3);
  assert.equal(c.unassignedDocumentCount, 2);
  assert.equal(c.departments.length, 2);
  const facet = requests.at(-1);
  assert.equal(facet.include_department_counts, true);
  assert.equal(facet.period, 'all');
  assert.equal(facet.limit, 1);
  assert.equal(facet.owner_department_id, undefined);
});
test('failed counts do not advertise empty or unauthorized libraries', () => {
  const {component: c, service} = setup();
  c.loadDepartmentCounts();
  service.listDocuments = () => throwError(() => Error('offline'));
  c.loadDepartmentCounts();
  assert.deepEqual(c.visibleDepartments, []);
  assert.equal(c.departmentCountsError, true);
  assert.equal(c.unassignedDocumentCount, null);
});
