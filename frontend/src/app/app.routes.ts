// src/app/app.routes.ts

import { Routes } from '@angular/router';
import { funnelProviderRouteGuard } from './core/auth/funnel-provider-access';
import { LoginComponent } from './pantalla-login/pantalla-login.component';
import { MainComponent } from './main/main.component';
import { PantallaVerTicketsComponent } from './pantalla-ver-tickets/pantalla-ver-tickets.component';
import { AdminPermisosComponent } from './admin-permisos/admin-permisos.component';
import { AuthGuard } from './guards/auth.guard';
import { AdminGuard } from './guards/admin.guard';
import { AdmicorpGuard } from './guards/admicorp.guard';
import { controlAccessGuard } from './control-center/control-access.guard';
import { LayoutComponent } from './layout/layout.component';
import { AdminPanelComponent } from './admin-panel/admin-panel.component';
import { CrearTicketRefactorComponent } from './pantalla-crear-ticket/crear-ticket-refactor.component';
import { PmBitacorasMobileComponent } from './pm/pm-bitacoras-mobile/pm-bitacoras-mobile.component';
import { PmConsultaHistorialComponent } from './pm/pm-consulta-historial/pm-consulta-historial.component';
import { PmConfiguracionProgramacionComponent } from './pm/pm-configuracion-programacion/pm-configuracion-programacion.component';
import { PmCalendarioComponent } from './pm/pm-calendario/pm-calendario.component';
import { WarehouseHomeComponent } from './warehouse/warehouse-home.component';
import { TrackDashboardComponent } from './warehouse/track-dashboard/track-dashboard.component';
import { TrackKpiDesempenoComponent } from './warehouse/track-kpi-desempeno/track-kpi-desempeno.component';
import { TrackForecastComponent } from './warehouse/track-forecast/track-forecast.component';
import { TrackBranchHistoryComponent } from './warehouse/track-dashboard/track-branch-history/track-branch-history.component';
import { CommercialPromotionsComponent } from './warehouse/commercial-promotions/commercial-promotions.component';
import { trackRegionalOperationalAccessGuard } from './warehouse/track-intelligence-regional-operational/track-regional-operational-access.guard';
import { trackTiendaCompositionAccessGuard } from './warehouse/track-tienda-composition/track-tienda-composition-access.guard';
import { MarketingSalesFunnelAccessGuard } from './marketing-sales-funnel/marketing-sales-funnel-access.guard';
import { contactCenterAccessGuard } from './contact-center/contact-center-access.guard';
import { sportsAnalysisAccessGuard } from './sports-analysis/sports-analysis-access.guard';
import { purchaseRequisitionAccessGuard } from './purchase-requisitions/purchase-requisition-access.guard';
import { supportChatAccessGuard } from './support-chat/support-chat-access.guard';
import { systemDailyCheckBiAccessGuard } from './system-daily-check-bi/system-daily-check-bi-access.guard';
import { automationControlAccessGuard } from './automation-control/automation-control-access.guard';





const applicationRoutes: Routes = [
  { path: '', redirectTo: 'login', pathMatch: 'full' },
  { path: 'login', component: LoginComponent },
  {
    path: 'foto-chat/:codigo',
    loadComponent: () => import('./support-chat/support-phone-upload.component')
      .then(m => m.SupportPhoneUploadComponent),
  },
  {
    path: 'admin',
    component: AdminPanelComponent,
  },
  {
    path: 'test-select',
    loadComponent: () => import('./prueba-select/prueba-select.component').then(m => m.PruebaSelectComponent)
  },

  {
    path: '',
    component: LayoutComponent,
    canActivate: [AuthGuard],
    children: [
      {
        path: 'control',
        canActivate: [controlAccessGuard],
        loadComponent: () =>
          import('./control-center/control-center.component')
            .then(m => m.ControlCenterComponent),
      },
      {
        path: 'main',
        component: MainComponent,
        children: [
          { path: '', redirectTo: 'ver-tickets', pathMatch: 'full' },
          { path: 'crear-ticket', component: CrearTicketRefactorComponent },
          { path: 'ver-tickets', component: PantallaVerTicketsComponent },
          {
            path: 'requisiciones',
            canActivate: [purchaseRequisitionAccessGuard],
            loadComponent: () =>
              import('./purchase-requisitions/purchase-requisitions.component')
                .then(m => m.PurchaseRequisitionsComponent),
          },
          {
            path: 'chat-sistemas',
            canActivate: [supportChatAccessGuard],
            loadComponent: () =>
              import('./support-chat/support-chat.component')
                .then(m => m.SupportChatComponent),
          },
        ],
      },
      {
        path: 'admin-permisos',
        component: AdminPermisosComponent,
        canActivate: [AdminGuard],
      },
      {
        path: 'admin/permisos-observabilidad',
        canActivate: [AdminGuard],
        loadComponent: () =>
          import('./permissions-observability/permissions-observability.component')
            .then(m => m.PermissionsObservabilityComponent),
      },
      {
        path: 'admin/usuarios',
        canActivate: [AdmicorpGuard],
        loadComponent: () =>
          import('./pages/admin-usuarios/admin-usuarios.component')
            .then(m => m.AdminUsuariosComponent),
      },
      {
        path: 'inventario',
        canActivate: [AuthGuard],
        loadChildren: () => import('./inventario/inventario.routes').then(m => m.INVENTARIO_ROUTES)
      },
      {
        path: 'pm/bitacoras-mobile',
        component: PmBitacorasMobileComponent,
      },
      {
        path: 'pm/escritorio-preventivo',
        loadComponent: () =>
          import('./pm/pm-escritorio-preventivo/pm-escritorio-preventivo.component')
            .then(m => m.PmEscritorioPreventComponent),
      },
      {
        path: 'pm/consulta-historial',
        component: PmConsultaHistorialComponent
      },
      {
        path: 'pm/configuracion-programacion',
        component: PmConfiguracionProgramacionComponent,
      },
      {
        path: 'pm/calendario',
        component: PmCalendarioComponent,
      },
      {
        path: 'maintenance-planner',
        loadComponent: () =>
          import('./maintenance-planner/maintenance-planner.component')
            .then(m => m.MaintenancePlannerComponent),
      },
      {
        path: 'catalogos',
        loadChildren: () => import('./inventario/catalogos/catalogos-routing.module').then(m => m.CatalogosRoutingModule)
      },
      {
        path: 'carga-masiva',
        loadComponent: () => import('./inventario/carga-masiva/pantalla-carga-masiva.component')
          .then(m => m.PantallaCargaMasivaComponent)
      },
      {
        path: 'admin-usuarios-sucursales',
        canActivate: [AdminGuard],
        loadComponent: () =>
          import('./pages/admin-usuarios-sucursales/admin-usuarios-sucursales.component')
            .then(m => m.AdminUsuariosSucursalesComponent),
      },
      {
        path: 'admin-usuarios-sucursales/:userId',
        canActivate: [AdminGuard],
        loadComponent: () =>
          import('./pages/admin-usuarios-sucursales/admin-usuarios-sucursales.component')
            .then(m => m.AdminUsuariosSucursalesComponent),
      },
{
        path: 'planeacion/metas',
        loadComponent: () =>
          import('./planning/targets/planning-targets-home/planning-targets-home.component')
            .then((m) => m.PlanningTargetsHomeComponent),
      },
      {
        path: 'planeacion/metas/:batchId',
        loadComponent: () =>
          import('./planning/targets/planning-target-batch-detail/planning-target-batch-detail.component')
            .then((m) => m.PlanningTargetBatchDetailComponent),
      },
      {
        path: 'warehouse',
        component: WarehouseHomeComponent,
      },
      {
        path: 'warehouse/track',
        component: TrackDashboardComponent,
      },
      {
        path: 'warehouse/track/tienda-composition',
        canActivate: [trackTiendaCompositionAccessGuard],
        loadComponent: () =>
          import('./warehouse/track-tienda-composition/track-tienda-composition.component')
            .then(m => m.TrackTiendaCompositionComponent),
      },
      {
        path: 'contact-center',
        canActivate: [contactCenterAccessGuard],
        loadComponent: () =>
          import('./contact-center/contact-center.component')
            .then(m => m.ContactCenterComponent),
      },
      {
        path: 'marketing-conversion',
        canActivate: [AdmicorpGuard],
        loadComponent: () =>
          import('./marketing-conversion/marketing-conversion.component')
            .then(m => m.MarketingConversionComponent),
      },
      {
        path: 'marketing-conversion/venta-total',
        canActivate: [MarketingSalesFunnelAccessGuard],
        loadComponent: () =>
          import('./marketing-sales-funnel/marketing-sales-funnel.component')
            .then(m => m.MarketingSalesFunnelComponent),
      },
      {
        path: 'marketing-conversion/venta-total-original',
        canActivate: [MarketingSalesFunnelAccessGuard],
        loadComponent: () =>
          import('./marketing-sales-funnel/marketing-sales-funnel-original.component')
            .then(m => m.MarketingSalesFunnelOriginalComponent),
      },
      {
        path: 'marketing/google-ads',
        canActivate: [AdminGuard],
        loadComponent: () =>
          import('./google-ads/google-ads-admin.component')
            .then(m => m.GoogleAdsAdminComponent),
      },
      {
        path: 'marketing/reactivation',
        redirectTo: 'marketing/campaigns-v2',
        pathMatch: 'full',
      },
      {
        path: 'marketing/iventas-consumption',
        canActivate: [AdmicorpGuard],
        loadComponent: () =>
          import('./marketing-iventas-consumption/marketing-iventas-consumption.component')
            .then(m => m.MarketingIVentasConsumptionComponent),
      },
      {
        path: 'marketing/campaigns-v2',
        loadComponent: () =>
          import('./marketing-campaign-v2/marketing-campaign-v2-page.component')
            .then(m => m.MarketingCampaignV2PageComponent),
      },
      {
        path: 'warehouse/track/kpi-desempeno',
        component: TrackKpiDesempenoComponent,
      },
      {
        path: 'warehouse/track/forecast-center',
        loadComponent: () =>
          import('./warehouse/track-forecast-center/track-forecast-center.component')
            .then(m => m.TrackForecastCenterComponent),
      },
      {
        path: 'warehouse/track/forecast/branches/:sucursalCanon',
        loadComponent: () =>
          import('./warehouse/track-forecast-branch-detail/track-forecast-branch-detail.component')
            .then(m => m.TrackForecastBranchDetailComponent),
      },
      {
        path: 'warehouse/track/forecast',
        component: TrackForecastComponent,
      },
      {
        path: 'warehouse/track-intelligence/regional',
        loadComponent: () =>
          import('./warehouse/track-intelligence-regional/track-intelligence-regional.component')
            .then(m => m.TrackIntelligenceRegionalComponent),
      },
      {
        path: 'warehouse/track-intelligence/regional-operational',
        canActivate: [trackRegionalOperationalAccessGuard],
        loadComponent: () =>
          import('./warehouse/track-intelligence-regional-operational/track-intelligence-regional-operational.component')
            .then(m => m.TrackIntelligenceRegionalOperationalComponent),
      },
      {
        path: 'warehouse/track-intelligence/branch/:sucursalCanon',
        canActivate: [trackRegionalOperationalAccessGuard],
        loadComponent: () =>
          import('./warehouse/track-intelligence-branch-operational/track-intelligence-branch-operational.component')
            .then(m => m.TrackIntelligenceBranchOperationalComponent),
      },
      {
        path: 'warehouse/track/sucursal/:sucursalCanon',
        component: TrackBranchHistoryComponent,
      },
      {
        path: 'warehouse/comercial/promociones',
        component: CommercialPromotionsComponent,
      },
      {
        path: 'nube-corporativa',
        loadChildren: () =>
          import('./internal-documents/internal-documents.routes')
            .then(m => m.INTERNAL_DOCUMENTS_ROUTES),
      },
      {
        path: 'aperturas',
        loadChildren: () =>
          import('./openings/openings.routes').then((m) => m.OPENINGS_ROUTES),
      },
      {
        path: 'rpa/gasca-sms',
        loadComponent: () =>
          import('./rpa/gasca-sms/gasca-sms-requests.component')
            .then(m => m.GascaSmsRequestsComponent),
      },
      {
        path: 'analisis-deportivo/aforo-asistencia',
        canActivate: [sportsAnalysisAccessGuard],
        loadComponent: () =>
          import('./sports-analysis/attendance/attendance-dashboard.component')
            .then((m) => m.AttendanceDashboardComponent),
      },
      {
        path: 'control-rutinas',
        loadChildren: () =>
          import('./routine-control/routine-control.routes')
            .then((m) => m.ROUTINE_CONTROL_ROUTES),
      },
      {
        path: 'sistemas/automatizaciones',
        canActivate: [automationControlAccessGuard],
        loadComponent: () => import('./automation-control/automation-control.component')
          .then(m => m.AutomationControlComponent),
      },
      {
        path: 'sistemas/salud',
        canActivate: [systemDailyCheckBiAccessGuard],
        loadComponent: () =>
          import('./system-daily-check-bi/system-daily-check-bi.component')
            .then((m) => m.SystemDailyCheckBiComponent),
      },
    ],
  },

  { path: '**', redirectTo: 'login', pathMatch: 'full' },
];

export const routes: Routes = [{
  path: '',
  canActivateChild: [funnelProviderRouteGuard],
  children: applicationRoutes,
}];
