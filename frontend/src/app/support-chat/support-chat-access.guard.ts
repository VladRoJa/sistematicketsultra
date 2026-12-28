import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';

import { SupportChatService } from './support-chat.service';

export const supportChatAccessGuard: CanActivateFn = () => {
  const chat = inject(SupportChatService);
  const router = inject(Router);

  return chat.getAccess().pipe(
    map(access => access.allowed || router.createUrlTree(['/main/ver-tickets'])),
    catchError(() => of(router.createUrlTree(['/main/ver-tickets']))),
  );
};
