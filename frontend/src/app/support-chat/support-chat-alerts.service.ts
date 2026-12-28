import { Injectable } from '@angular/core';
import { BehaviorSubject } from 'rxjs';
import { map } from 'rxjs/operators';

import { SupportChatService, SupportUnread } from './support-chat.service';

/** Lo que esta cuenta no ha leído. Lo comparten el aviso flotante y la pantalla del chat. */
@Injectable({ providedIn: 'root' })
export class SupportChatAlertsService {
  private readonly rows = new BehaviorSubject<SupportUnread[]>([]);
  private readonly readUpTo = new Map<number, number>();

  readonly unread$ = this.rows.asObservable();
  readonly countByConversation$ = this.unread$.pipe(
    map(rows => new Map(rows.map(row => [row.conversation_id, row.count]))),
  );

  constructor(private readonly chat: SupportChatService) {}

  /** Una consulta que salió antes de leer no debe revivir el aviso. */
  update(rows: SupportUnread[]): void {
    this.rows.next(rows.filter(
      row => row.last_message_id > (this.readUpTo.get(row.conversation_id) ?? 0),
    ));
  }

  markRead(conversationId: number, messageId: number): void {
    if (messageId <= (this.readUpTo.get(conversationId) ?? 0)) return;
    this.chat.markRead(conversationId, messageId).subscribe({
      next: () => {
        this.readUpTo.set(conversationId, messageId);
        this.update(this.rows.value);
      },
      // Se vuelve a intentar en la siguiente actualización de la conversación.
      error: () => undefined,
    });
  }

  clear(): void {
    this.readUpTo.clear();
    this.rows.next([]);
  }
}
