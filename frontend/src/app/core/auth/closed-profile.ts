import { inject } from '@angular/core';
import { CanActivateChildFn, Router } from '@angular/router';
import { JwtHelperService } from '@auth0/angular-jwt';

import { SUPPORT_CHAT_MENU_ITEM } from '../../support-chat/support-chat-menu';
import { FUNNEL_ORIGINAL_PATH, FUNNEL_PROVIDER_ROLE } from './funnel-provider-access';
import { SessionService } from './session.service';

/** Cuenta de recepción que solo entra al chat con Sistemas. */
export const CHAT_RECEPTION_ROLE = 'RECEPCION_CHAT';

/** Única pantalla que ve un perfil cerrado; el servidor rechaza lo demás. */
export interface ClosedProfile {
  label: string;
  path: string;
}

const CLOSED_PROFILES: Record<string, ClosedProfile> = {
  [FUNNEL_PROVIDER_ROLE]: { label: 'Funnel Venta Nueva · Original', path: FUNNEL_ORIGINAL_PATH },
  [CHAT_RECEPTION_ROLE]: SUPPORT_CHAT_MENU_ITEM,
};

export function closedProfileOf(user: any): ClosedProfile | null {
  return CLOSED_PROFILES[String(user?.rol ?? user?.role ?? '').trim().toUpperCase()] ?? null;
}

export const closedProfileRouteGuard: CanActivateChildFn = (_route, state) => {
  const session = inject(SessionService);
  const router = inject(Router);
  let user = session.getUser();
  if (!user && session.getToken()) {
    try {
      user = inject(JwtHelperService).decodeToken(session.getToken()!);
    } catch {
      return router.parseUrl('/login');
    }
  }
  const profile = closedProfileOf(user);
  const path = state.url.split(/[?#]/)[0];
  // La página del QR es pública: funciona aunque el celular tenga otra sesión.
  return !profile || path === profile.path || path === '/login' || path.startsWith('/foto-chat/')
    ? true : router.parseUrl(profile.path);
};
