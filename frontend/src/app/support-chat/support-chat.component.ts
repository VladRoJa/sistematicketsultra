import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, ElementRef, OnDestroy, OnInit, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { EMPTY, Observable, Subject, Subscription, concat, defer, of, timer } from 'rxjs';
import { catchError, exhaustMap, filter, finalize, switchMap, takeLast, takeUntil, tap } from 'rxjs/operators';

import { AuthActivityService } from '../core/auth/auth-activity.service';
import { SupportAttachmentComponent } from './support-attachment.component';
import { SupportCategoryPickerComponent } from './support-category-picker.component';
import { SupportChatAlertsService } from './support-chat-alerts.service';
import { SupportChatPushService } from './support-chat-push.service';
import { SupportFilePickerComponent } from './support-file-picker.component';
import {
  SupportChatAccess,
  SupportChatService,
  SupportClassification,
  SupportConversation,
  SupportDraft,
  SupportFilter,
  SupportMessage,
  SupportMessagePage,
  SupportNotSupportReason,
  SupportResolution,
  SupportState,
} from './support-chat.service';

const MESSAGES_REFRESH_MS = 5000;
const LIST_REFRESH_MS = 15000;
const MAX_FILES = 5;
const MAX_IMAGE_MB = 20;
const MAX_VIDEO_MB = 50;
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
  imports: [
    CommonModule, FormsModule, SupportAttachmentComponent, SupportCategoryPickerComponent,
    SupportFilePickerComponent,
  ],
  templateUrl: './support-chat.component.html',
  styleUrls: ['./support-chat.component.css'],
})
export class SupportChatComponent implements OnInit, OnDestroy {
  @ViewChild('thread') private thread?: ElementRef<HTMLElement>;

  readonly stateLabels = STATE_LABELS;
  readonly unreadCounts$ = this.alerts.countByConversation$;

  access: SupportChatAccess | null = null;
  conversations: SupportConversation[] = [];
  classifications: SupportClassification[] = [];
  selected: SupportConversation | null = null;
  messages: SupportMessage[] = [];

  filter: SupportFilter = 'open';
  composingNew = false;
  resolutionOpen = false;
  /** Clasificar sin cerrar todavía. */
  categoryOpen = false;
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
  files: File[] = [];
  uploadPercent: number | null = null;
  /** null: Sistemas todavía no dice si fue un soporte. */
  wasSupport: boolean | null = null;
  notSupportReason: SupportNotSupportReason | null = null;
  classificationId: number | null = null;
  resolutionNote = '';

  private readonly destroyed = new Subject<void>();
  private messagesPolling?: Subscription;
  private draft: SupportDraft | null = null;
  /** Reintentar un archivo conserva su identificador: el servidor no lo duplica. */
  private readonly fileIds = new WeakMap<File, string>();
  /** Asunto que pidió abrir un aviso. */
  private requestedId: number | null = null;

  constructor(
    private readonly chat: SupportChatService,
    private readonly activity: AuthActivityService,
    private readonly alerts: SupportChatAlertsService,
    readonly push: SupportChatPushService,
    private readonly route: ActivatedRoute,
    private readonly router: Router,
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
        this.watchRequestedTopic();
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

  get emptyListText(): string {
    if (this.filter === 'unclassified') return 'No hay soportes por clasificar.';
    return this.filter === 'closed' ? 'Todavía no hay soportes cerrados.' : 'No hay soportes abiertos.';
  }

  get suggestion(): SupportClassification | null {
    if (this.selected?.classification_status !== 'PENDING') return null;
    const id = this.selected.suggested_classification_id;
    return this.classifications.find(option => option.id === id) ?? null;
  }

  get currentCategory(): SupportClassification | null {
    const id = this.selected?.classification_id;
    return this.classifications.find(option => option.id === id) ?? null;
  }

  get resolutionButton(): string {
    if (this.isClosed) return 'Guardar';
    if (this.wasSupport === false) return 'Cerrar sin ticket';
    return this.selected?.state === 'PENDING_CLOSE' ? 'Confirmar cierre' : 'Pedir confirmación';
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

  /** «Foto» o «Video» lo pone el servidor cuando no escribieron nada. */
  hasText(message: SupportMessage): boolean {
    return !message.attachment || (message.body !== 'Foto' && message.body !== 'Video');
  }

  async addFiles(added: File[]): Promise<void> {
    this.actionError = '';
    const topic = this.selected?.id;
    for (const file of added) {
      const isVideo = file.type.startsWith('video/');
      const limit = isVideo ? MAX_VIDEO_MB : MAX_IMAGE_MB;
      if (!isVideo && !file.type.startsWith('image/')) {
        this.actionError = 'Solo se pueden mandar fotos o videos.';
      } else if (file.size > limit * 1024 ** 2) {
        this.actionError = `${isVideo ? 'El video' : 'La foto'} pesa más de ${limit} MB.`
          + (isVideo ? ' Manda uno más corto.' : '');
      } else if (this.files.length >= MAX_FILES) {
        this.actionError = `Puedes mandar hasta ${MAX_FILES} archivos a la vez.`;
      } else {
        const copy = await this.copyFile(file);
        // Mientras se leía pudo abrir otro asunto.
        if (this.selected?.id !== topic) return;
        if (copy) this.files = [...this.files, copy];
        else this.actionError = `No se pudo leer ${file.name}. Guárdalo en el celular y elígelo otra vez.`;
      }
    }
  }

  /** Android puede retirar el permiso de lectura antes de enviar: se lee al elegirlo. */
  private async copyFile(file: File): Promise<File | null> {
    try {
      return new File([await file.arrayBuffer()], file.name, { type: file.type });
    } catch {
      return null;
    }
  }

  removeFile(position: number): void {
    this.files = this.files.filter((_file, index) => index !== position);
  }

  /** Pegar una captura de pantalla. */
  onPaste(event: ClipboardEvent): void {
    const pasted = Array.from(event.clipboardData?.files ?? []);
    if (!pasted.length) return;
    event.preventDefault();
    this.addFiles(pasted);
  }

  isMine(message: SupportMessage): boolean {
    return message.kind === 'USER' && message.side === this.access?.side;
  }

  saveName(): void {
    localStorage.setItem(this.nameKey, this.authorName.trim());
  }

  setFilter(status: SupportFilter): void {
    if (this.filter === status) return;
    this.filter = status;
    this.conversations = [];
    this.loadingList = true;
    this.refreshList().subscribe();
  }

  openNew(): void {
    this.messagesPolling?.unsubscribe();
    this.selected = null;
    this.messages = [];
    this.files = [];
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
    this.requestedId = null;
    const changed = this.selected?.id !== conversation.id;
    this.composingNew = false;
    this.mobileThread = true;
    if (!changed) return;

    this.selected = conversation;
    this.messages = [];
    this.messageText = '';
    this.files = [];
    this.draft = null;
    this.actionError = '';
    this.closeResolution();
    this.loadingMessages = true;
    this.startMessagesRefresh(conversation.id);
  }

  createConversation(): void {
    const text = this.newText.trim();
    if (!text || this.nameMissing) return;
    const request = this.chat.createConversation(this.draftFor(text)).pipe(
      switchMap(conversation => this.files.length ? this.upload(conversation.id) : of(conversation)),
    );
    this.run(request, conversation => {
      this.newText = '';
      this.filter = 'open';
      this.refreshList().subscribe();
      this.select(conversation);
    });
  }

  send(): void {
    const text = this.messageText.trim();
    if (!this.selected || this.nameMissing || (!text && !this.files.length)) return;
    if (this.files.length) {
      this.run(this.upload(this.selected.id, text));
      return;
    }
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

  createTicket(): void {
    if (this.selected) this.run(this.chat.createTicket(this.selected.id));
  }

  classify(category: number | null): void {
    if (!this.selected || category === null) return;
    this.run(this.chat.classify(this.selected.id, { classification_id: category }), () => {
      this.categoryOpen = false;
    });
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
    if (!this.selected) return;
    const body = this.resolutionBody();
    if (!body) {
      this.actionError = !this.wasSupport ? 'Elige por qué no fue un soporte.'
        : this.classificationId === null ? 'Falta tocar una categoría de la lista.'
        : 'Escribe qué era y cómo se resolvió.';
      return;
    }
    const { id, state } = this.selected;
    const request = state === 'CLOSED' ? this.chat.classify(id, body)
      : state === 'PENDING_CLOSE' ? this.chat.confirmClose(id, body)
      : this.chat.requestClose(id, body);
    this.run(request, () => this.closeResolution());
  }

  closeResolution(): void {
    this.resolutionOpen = false;
    this.categoryOpen = false;
    this.wasSupport = null;
    this.notSupportReason = null;
    this.resolutionNote = '';
    this.classificationId = null;
    this.actionError = '';
  }

  openResolution(): void {
    this.actionError = '';
    this.categoryOpen = false;
    // Con ticket ya creado no hay nada que preguntar.
    this.wasSupport = this.selected?.ticket_id ? true : null;
    this.notSupportReason = null;
    this.classificationId = (this.currentCategory ?? this.suggestion)?.id ?? null;
    this.resolutionNote = this.selected?.resolution_note ?? '';
    this.resolutionOpen = true;
  }

  private resolutionBody(): SupportResolution | null {
    const note = this.resolutionNote.trim();
    if (this.wasSupport) {
      return this.classificationId !== null && note
        ? { classification_id: this.classificationId, resolution_note: note } : null;
    }
    return this.notSupportReason
      ? { not_support: true, reason: this.notSupportReason, resolution_note: note } : null;
  }

  private get nameKey(): string {
    return NAME_STORAGE_PREFIX + (this.access?.username ?? '');
  }

  /** Uno por uno; lo que ya subió sale de la lista aunque falle el siguiente. */
  private upload(conversationId: number, text = ''): Observable<SupportConversation> {
    return concat(...this.files.map((file, index) => defer(() => {
      const id = this.fileIds.get(file) ?? this.newClientId();
      this.fileIds.set(file, id);
      const draft = {
        text: index === 0 ? text : '', client_id: id, author_name: this.authorName.trim(),
      };
      return this.chat
        .sendFile(conversationId, file, draft, percent => (this.uploadPercent = percent))
        .pipe(tap(() => {
          this.files = this.files.filter(item => item !== file);
          if (draft.text) this.messageText = '';
        }));
    }))).pipe(takeLast(1), finalize(() => (this.uploadPercent = null)));
  }

  private newClientId(): string {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  }

  /** Reintentar el mismo texto conserva el identificador: el servidor no lo duplica. */
  private draftFor(text: string): SupportDraft {
    if (this.draft?.text !== text) {
      this.draft = { text, client_id: this.newClientId(), author_name: '' };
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
    const filter = this.filter;
    return new Observable<never>(observer => this.chat.getConversations(filter)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: rows => {
          if (filter === this.filter) {
            this.conversations = this.sort(rows);
            this.listError = '';
            this.loadingList = false;
            this.openRequestedTopic();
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

  private watchRequestedTopic(): void {
    this.route.queryParamMap.pipe(takeUntil(this.destroyed)).subscribe(params => {
      const id = Number(params.get('asunto'));
      if (!id) return;
      this.requestedId = id;
      if (this.filter === 'open') this.refreshList().subscribe();
      else this.setFilter('open');
      // Sin el parámetro, el siguiente aviso del mismo asunto vuelve a abrirlo.
      void this.router.navigate([], { relativeTo: this.route, queryParams: {}, replaceUrl: true });
    });
  }

  private openRequestedTopic(): void {
    if (this.requestedId === null || this.filter !== 'open') return;
    const topic = this.conversations.find(item => item.id === this.requestedId);
    if (topic) {
      this.select(topic);
      return;
    }
    // Ya cerrado no está en la lista de abiertos, pero el aviso debe poder abrirlo.
    const id = this.requestedId;
    this.requestedId = null;
    this.chat.getMessages(id, 0).pipe(takeUntil(this.destroyed)).subscribe({
      next: page => this.select(page.conversation),
      error: error => (this.listError = this.describe(error)),
    });
  }

  /** Cuenta como leído solo si la persona tiene esta ventana al frente. */
  private markRead(): void {
    const last = this.messages[this.messages.length - 1];
    if (this.selected && last && document.hasFocus() && this.canPoll()) {
      this.alerts.markRead(this.selected.id, last.id);
    }
  }

  private applyPage(page: SupportMessagePage): void {
    this.loadingMessages = false;
    if (page.messages.length) {
      const stick = this.isAtBottom() || page.messages.some(message => this.isMine(message));
      this.messages = [...this.messages, ...page.messages];
      if (stick) this.scrollToBottom();
    }
    this.applyConversation(page.conversation);
    this.markRead();
    if (page.has_more) this.startMessagesRefresh(page.conversation.id);
  }

  private applyConversation(conversation: SupportConversation): void {
    if (this.selected?.id === conversation.id) {
      this.selected = conversation;
      // Si se cerró solo mientras Sistemas escribía, lo escrito sirve para clasificarlo.
      if (conversation.state === 'CLOSED' && !conversation.needs_classification) {
        this.resolutionOpen = false;
      }
    }
    const belongs = this.filter === 'unclassified'
      ? conversation.needs_classification
      : (conversation.state === 'CLOSED') === (this.filter === 'closed');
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
    if (error instanceof HttpErrorResponse && error.status >= 500) {
      return error.error?.mensaje || `El servidor no pudo completarlo (error ${error.status}).`;
    }
    return GENERIC_ERROR;
  }
}
