import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';

import { closedProfileOf } from '../core/auth/closed-profile';
import { SessionService } from '../core/auth/session.service';
import { SupportChatService } from './support-chat.service';

export const supportChatAccessGuard: CanActivateFn = () => {
  const chat = inject(SupportChatService);
  const router = inject(Router);
  // Un perfil cerrado no tiene otra pantalla a dónde ir: el chat le muestra el error.
  if (closedProfileOf(inject(SessionService).getUser())) return true;

  return chat.getAccess().pipe(
    map(access => access.allowed || router.createUrlTree(['/main/ver-tickets'])),
    catchError(() => of(router.createUrlTree(['/main/ver-tickets']))),
  );
};
