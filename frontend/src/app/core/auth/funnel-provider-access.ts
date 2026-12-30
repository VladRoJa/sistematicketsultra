export const FUNNEL_ORIGINAL_PATH = '/marketing-conversion/venta-total-original';
export const FUNNEL_PROVIDER_ROLE = 'PROVEEDOR_FUNNEL_ORIGINAL';

export function isFunnelProvider(user: any): boolean {
  return String(user?.rol ?? user?.role ?? '').trim().toUpperCase() === FUNNEL_PROVIDER_ROLE;
}
