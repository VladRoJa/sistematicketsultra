import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, Input, NgZone, OnDestroy, OnInit } from '@angular/core';
import { Router } from '@angular/router';
import { EMPTY, Subject, timer } from 'rxjs';
import { catchError, exhaustMap, filter, takeUntil } from 'rxjs/operators';

import { AuthActivityService } from '../core/auth/auth-activity.service';
import { SessionService } from '../core/auth/session.service';
import { SupportChatAlertsService } from './support-chat-alerts.service';
import { SupportChatPushService } from './support-chat-push.service';
import { SUPPORT_CHAT_MENU_ITEM } from './support-chat-menu';
import { SupportChatService, SupportUnread } from './support-chat.service';

const REFRESH_MS = 15000;
const ALERTED_STORAGE_PREFIX = 'suite.supportChat.alerted.';

/** Avisa de mensajes nuevos en cualquier pantalla de la suite abierta. */
@Component({
  selector: 'app-support-chat-alert',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './support-chat-alert.component.html',
  styleUrls: ['./support-chat-alert.component.css'],
})
export class SupportChatAlertComponent implements OnInit, OnDestroy {
  @Input() pushKey: string | null = null;

  unread: SupportUnread[] = [];

  private dismissedUpTo = 0;
  private audio?: AudioContext;
  private readonly baseTitle = document.title;
  private readonly destroyed = new Subject<void>();
  private readonly storageKey: string;
  /** Tocaron un aviso con la suite ya abierta. */
  private readonly onWorkerMessage = (event: MessageEvent): void => {
    if (event.data?.type !== 'support-chat-open') return;
    this.zone.run(() => this.open(event.data.conversationId));
  };

  constructor(
    private readonly chat: SupportChatService,
    private readonly alerts: SupportChatAlertsService,
    private readonly push: SupportChatPushService,
    private readonly activity: AuthActivityService,
    private readonly router: Router,
    private readonly zone: NgZone,
    session: SessionService,
  ) {
    this.storageKey = ALERTED_STORAGE_PREFIX + (session.getUser()?.username ?? '');
  }

  ngOnInit(): void {
    void this.push.start(this.pushKey);
    navigator.serviceWorker?.addEventListener('message', this.onWorkerMessage);
    const forbidden = new Subject<void>();
    this.alerts.unread$.pipe(takeUntil(this.destroyed)).subscribe(rows => this.show(rows));
    timer(0, REFRESH_MS)
      .pipe(
        filter(() => !this.activity.isLocked()),
        exhaustMap(() => this.chat.getUnread().pipe(
          catchError((error: HttpErrorResponse) => {
            if ([401, 403, 404].includes(error.status)) forbidden.next();
            return EMPTY;
          }),
        )),
        takeUntil(forbidden),
        takeUntil(this.destroyed),
      )
      .subscribe(rows => {
        this.alerts.update(rows);
        this.announce();
      });
  }

  ngOnDestroy(): void {
    navigator.serviceWorker?.removeEventListener('message', this.onWorkerMessage);
    this.destroyed.next();
    this.destroyed.complete();
    this.alerts.clear();
    document.title = this.baseTitle;
    void this.audio?.close();
  }

  /** En la pantalla del chat la lista ya marca lo nuevo. */
  get visible(): boolean {
    return !!this.unread.length && this.newest > this.dismissedUpTo
      && !this.router.url.startsWith(SUPPORT_CHAT_MENU_ITEM.path);
  }

  get total(): number {
    return this.unread.reduce((sum, row) => sum + row.count, 0);
  }

  get title(): string {
    return this.total === 1 ? 'Mensaje nuevo' : `${this.total} mensajes nuevos`;
  }

  dismiss(): void {
    this.dismissedUpTo = this.newest;
  }

  open(conversationId: number | null): void {
    void this.router.navigate([SUPPORT_CHAT_MENU_ITEM.path], {
      queryParams: conversationId ? { asunto: conversationId } : {},
    });
  }

  private get newest(): number {
    return this.unread[0]?.last_message_id ?? 0;
  }

  private show(rows: SupportUnread[]): void {
    this.unread = rows;
    document.title = this.total ? `(${this.total}) ${this.baseTitle}` : this.baseTitle;
  }

  /** Suena una vez por mensaje aunque haya varias pestañas de la suite. */
  private announce(): void {
    if (this.newest <= Number(localStorage.getItem(this.storageKey) ?? 0)) return;
    localStorage.setItem(this.storageKey, String(this.newest));
    this.playSound();
  }

  private playSound(): void {
    try {
      this.audio ??= new AudioContext();
      const audio = this.audio;
      // Sin un clic previo en la página el navegador lo mantiene en silencio.
      void audio.resume().catch(() => undefined);
      [660, 880].forEach((frequency, index) => {
        const start = audio.currentTime + index * 0.16;
        const tone = audio.createOscillator();
        const volume = audio.createGain();
        tone.frequency.value = frequency;
        volume.gain.setValueAtTime(0.15, start);
        volume.gain.exponentialRampToValueAtTime(0.001, start + 0.15);
        tone.connect(volume).connect(audio.destination);
        tone.start(start);
        tone.stop(start + 0.15);
      });
    } catch {
      // Sin audio disponible queda el aviso visible.
    }
  }
}
