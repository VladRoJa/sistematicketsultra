import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, ElementRef, OnDestroy, OnInit, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { EMPTY, Observable, Subject, Subscription, timer } from 'rxjs';
import { catchError, exhaustMap, filter, finalize, takeUntil } from 'rxjs/operators';

import { AuthActivityService } from '../core/auth/auth-activity.service';
import {
  SupportChatAccess,
  SupportChatService,
  SupportClassification,
  SupportConversation,
  SupportDraft,
  SupportMessage,
  SupportMessagePage,
  SupportState,
} from './support-chat.service';

const MESSAGES_REFRESH_MS = 5000;
const LIST_REFRESH_MS = 15000;
const NAME_STORAGE_PREFIX = 'suite.supportChat.name.';
const GENERIC_ERROR = 'No se pudo completar. Revisa tu conexión e inténtalo de nuevo.';

const STATE_LABELS: Record<SupportState, string> = {
  NEW: 'Nuevo',
  IN_PROGRESS: 'En atención',
  PENDING_CLOSE: 'Falta confirmar',
  CLOSED: 'Cerrado',
};
const STATE_ORDER: Record<SupportState, number> = {
  NEW: 0, PENDING_CLOSE: 1, IN_PROGRESS: 2, CLOSED: 3,
};

@Component({
  selector: 'app-support-chat',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './support-chat.component.html',
  styleUrls: ['./support-chat.component.css'],
})
export class SupportChatComponent implements OnInit, OnDestroy {
  @ViewChild('thread') private thread?: ElementRef<HTMLElement>;

  readonly stateLabels = STATE_LABELS;

  access: SupportChatAccess | null = null;
  conversations: SupportConversation[] = [];
  classifications: SupportClassification[] = [];
  selected: SupportConversation | null = null;
  messages: SupportMessage[] = [];

  showClosed = false;
  composingNew = false;
  resolutionOpen = false;
  /** En celular se ve una sola columna: la lista o la conversación. */
  mobileThread = false;
  loadingList = true;
  loadingMessages = false;
  busy = false;
  listError = '';
  actionError = '';

  authorName = '';
  newText = '';
  messageText = '';
  classificationId: number | null = null;
  resolutionNote = '';

  private readonly destroyed = new Subject<void>();
  private messagesPolling?: Subscription;
  private draft: SupportDraft | null = null;

  constructor(
    private readonly chat: SupportChatService,
    private readonly activity: AuthActivityService,
  ) {}

  ngOnInit(): void {
    this.chat.getAccess().pipe(takeUntil(this.destroyed)).subscribe({
      next: access => {
        this.access = access;
        this.authorName = localStorage.getItem(this.nameKey) ?? '';
        if (this.isSupport) {
          this.loadClassifications();
        }
        this.startListRefresh();
      },
      error: error => {
        this.loadingList = false;
        this.listError = this.describe(error);
      },
    });
  }

  ngOnDestroy(): void {
    this.messagesPolling?.unsubscribe();
    this.destroyed.next();
    this.destroyed.complete();
  }

  get isSupport(): boolean {
    return this.access?.side === 'SUPPORT';
  }

  get title(): string {
    return this.isSupport ? 'Todas las sucursales' : `Sistemas · ${this.access?.branch_name ?? ''}`;
  }

  get summary(): string {
    const waiting = this.conversations.filter(item => item.state === 'NEW').length;
    return `${this.conversations.length} abiertos, ${waiting} sin responder`;
  }

  get nameMissing(): boolean {
    return !!this.access?.name_required && !this.authorName.trim();
  }

  get isClosed(): boolean {
    return this.selected?.state === 'CLOSED';
  }

  get canRequestClose(): boolean {
    return !!this.selected && !this.resolutionOpen
      && (this.selected.state === 'NEW' || this.selected.state === 'IN_PROGRESS');
  }

  get mustConfirm(): boolean {
    return this.selected?.state === 'PENDING_CLOSE' && !this.resolutionOpen
      && this.selected.close_requested_side !== this.access?.side;
  }

  get waitingOther(): boolean {
    return this.selected?.state === 'PENDING_CLOSE'
      && this.selected.close_requested_side === this.access?.side;
  }

  get otherSideName(): string {
    return this.isSupport ? this.selected?.branch_name ?? '' : 'Sistemas';
  }

  trackById(_index: number, item: { id: number }): number {
    return item.id;
  }

  isMine(message: SupportMessage): boolean {
    return message.side === this.access?.side;
  }

  saveName(): void {
    localStorage.setItem(this.nameKey, this.authorName.trim());
  }

  setShowClosed(closed: boolean): void {
    if (this.showClosed === closed) return;
    this.showClosed = closed;
    this.conversations = [];
    this.loadingList = true;
    this.refreshList().subscribe();
  }

  openNew(): void {
    this.messagesPolling?.unsubscribe();
    this.selected = null;
    this.messages = [];
    this.actionError = '';
    this.resolutionOpen = false;
    this.composingNew = true;
    this.mobileThread = true;
  }

  backToList(): void {
    this.mobileThread = false;
    this.composingNew = false;
  }

  select(conversation: SupportConversation): void {
    const changed = this.selected?.id !== conversation.id;
    this.composingNew = false;
    this.mobileThread = true;
    if (!changed) return;

    this.selected = conversation;
    this.messages = [];
    this.messageText = '';
    this.draft = null;
    this.actionError = '';
    this.closeResolution();
    this.loadingMessages = true;
    this.startMessagesRefresh(conversation.id);
  }

  createConversation(): void {
    const text = this.newText.trim();
    if (!text || this.nameMissing) return;
    this.run(this.chat.createConversation(this.draftFor(text)), conversation => {
      this.newText = '';
      this.showClosed = false;
      this.refreshList().subscribe();
      this.select(conversation);
    });
  }

  send(): void {
    const text = this.messageText.trim();
    if (!text || !this.selected || this.nameMissing) return;
    this.run(this.chat.sendMessage(this.selected.id, this.draftFor(text)), () => {
      this.messageText = '';
    });
  }

  onComposerEnter(event: Event): void {
    if ((event as KeyboardEvent).shiftKey) return;
    event.preventDefault();
    this.send();
  }

  take(): void {
    if (this.selected) this.run(this.chat.take(this.selected.id));
  }

  registerVideoCall(): void {
    if (this.selected) this.run(this.chat.registerVideoCall(this.selected.id));
  }

  requestClose(): void {
    if (!this.selected) return;
    if (this.isSupport) {
      this.openResolution();
      return;
    }
    this.run(this.chat.requestClose(this.selected.id, { author_name: this.authorName }));
  }

  confirmClose(): void {
    if (!this.selected) return;
    if (this.isSupport) {
      this.openResolution();
      return;
    }
    this.run(this.chat.confirmClose(this.selected.id, { author_name: this.authorName }));
  }

  rejectClose(): void {
    if (this.selected) {
      this.run(this.chat.rejectClose(this.selected.id, this.authorName));
    }
  }

  submitResolution(): void {
    const note = this.resolutionNote.trim();
    if (!this.selected || this.classificationId === null || !note) {
      this.actionError = 'Elige una clasificación y escribe una línea para poder cerrar.';
      return;
    }
    const body = { classification_id: this.classificationId, resolution_note: note };
    const request = this.selected.state === 'PENDING_CLOSE'
      ? this.chat.confirmClose(this.selected.id, body)
      : this.chat.requestClose(this.selected.id, body);
    this.run(request, () => this.closeResolution());
  }

  closeResolution(): void {
    this.resolutionOpen = false;
    this.resolutionNote = '';
    this.classificationId = null;
    this.actionError = '';
  }

  private openResolution(): void {
    this.actionError = '';
    this.resolutionOpen = true;
  }

  private get nameKey(): string {
    return NAME_STORAGE_PREFIX + (this.access?.username ?? '');
  }

  /** Reintentar el mismo texto conserva el identificador: el servidor no lo duplica. */
  private draftFor(text: string): SupportDraft {
    if (this.draft?.text !== text) {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      const id = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
      this.draft = { text, client_id: id, author_name: '' };
    }
    this.draft = { ...this.draft, author_name: this.authorName.trim() };
    return this.draft;
  }

  private run(
    request: Observable<SupportConversation>,
    onDone?: (conversation: SupportConversation) => void,
  ): void {
    if (this.busy) return;
    this.busy = true;
    this.actionError = '';
    request
      .pipe(finalize(() => (this.busy = false)), takeUntil(this.destroyed))
      .subscribe({
        next: conversation => {
          this.draft = null;
          onDone?.(conversation);
          if (this.selected?.id === conversation.id) {
            this.startMessagesRefresh(conversation.id);
          }
          this.applyConversation(conversation);
        },
        error: error => {
          this.actionError = this.describe(error);
          // Un 409 significa que la otra parte ya cambió algo: se muestra lo actual.
          if (error?.status === 409 && this.selected) {
            this.startMessagesRefresh(this.selected.id);
          }
        },
      });
  }

  private loadClassifications(): void {
    this.chat.getClassifications().pipe(takeUntil(this.destroyed)).subscribe({
      next: rows => (this.classifications = rows),
      error: error => (this.actionError = this.describe(error)),
    });
  }

  private startListRefresh(): void {
    timer(0, LIST_REFRESH_MS)
      .pipe(
        filter(tick => tick === 0 || this.canPoll()),
        exhaustMap(() => this.refreshList()),
        takeUntil(this.destroyed),
      )
      .subscribe();
  }

  private refreshList(): Observable<never> {
    const closed = this.showClosed;
    return new Observable<never>(observer => this.chat.getConversations(closed)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: rows => {
          if (closed === this.showClosed) {
            this.conversations = this.sort(rows);
            this.listError = '';
            this.loadingList = false;
          }
          observer.complete();
        },
        error: error => {
          this.listError = this.describe(error);
          this.loadingList = false;
          observer.complete();
        },
      }));
  }

  private startMessagesRefresh(conversationId: number): void {
    this.messagesPolling?.unsubscribe();
    this.messagesPolling = timer(0, MESSAGES_REFRESH_MS)
      .pipe(
        filter(tick => tick === 0 || (this.canPoll() && !this.isClosed)),
        exhaustMap(() => this.chat
          .getMessages(conversationId, this.messages[this.messages.length - 1]?.id ?? 0)
          .pipe(catchError(error => {
            this.loadingMessages = false;
            this.actionError = this.describe(error);
            return EMPTY;
          }))),
      )
      .subscribe(page => this.applyPage(page));
  }

  private applyPage(page: SupportMessagePage): void {
    this.loadingMessages = false;
    if (page.messages.length) {
      const stick = this.isAtBottom() || page.messages.some(message => this.isMine(message));
      this.messages = [...this.messages, ...page.messages];
      if (stick) this.scrollToBottom();
    }
    this.applyConversation(page.conversation);
    if (page.has_more) this.startMessagesRefresh(page.conversation.id);
  }

  private applyConversation(conversation: SupportConversation): void {
    if (this.selected?.id === conversation.id) {
      this.selected = conversation;
      if (conversation.state === 'CLOSED') this.resolutionOpen = false;
    }
    const belongs = (conversation.state === 'CLOSED') === this.showClosed;
    const others = this.conversations.filter(item => item.id !== conversation.id);
    this.conversations = this.sort(belongs ? [conversation, ...others] : others);
  }

  private sort(rows: SupportConversation[]): SupportConversation[] {
    return [...rows].sort((a, b) =>
      STATE_ORDER[a.state] - STATE_ORDER[b.state]
      || b.last_activity_at.localeCompare(a.last_activity_at));
  }

  /** Una pestaña oculta o bloqueada no pide datos. */
  private canPoll(): boolean {
    return !document.hidden && !this.activity.isLocked();
  }

  private isAtBottom(): boolean {
    const element = this.thread?.nativeElement;
    return !element || element.scrollHeight - element.scrollTop - element.clientHeight < 80;
  }

  private scrollToBottom(): void {
    setTimeout(() => {
      const element = this.thread?.nativeElement;
      if (element) element.scrollTop = element.scrollHeight;
    });
  }

  private describe(error: unknown): string {
    if (error instanceof HttpErrorResponse && error.status >= 400 && error.status < 500) {
      return error.error?.mensaje || GENERIC_ERROR;
    }
    return GENERIC_ERROR;
  }
}
