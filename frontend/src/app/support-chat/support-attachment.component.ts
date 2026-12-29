import { CommonModule } from '@angular/common';
import { Component, Input, OnDestroy, OnInit } from '@angular/core';
import { Subscription } from 'rxjs';

import { SupportAttachment, SupportChatService } from './support-chat.service';

/** Foto o video de un mensaje. El archivo pide sesión: se baja con la suite, no por enlace. */
@Component({
  selector: 'app-support-attachment',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './support-attachment.component.html',
  styleUrls: ['./support-attachment.component.css'],
})
export class SupportAttachmentComponent implements OnInit, OnDestroy {
  @Input() messageId = 0;
  @Input() attachment!: SupportAttachment;

  url: string | null = null;
  loading = false;
  failed = false;

  private download?: Subscription;

  constructor(private readonly chat: SupportChatService) {}

  ngOnInit(): void {
    // Un video puede pesar mucho: se baja solo si lo quieren ver.
    if (this.attachment.kind === 'IMAGE' && !this.attachment.deleted) this.load();
  }

  ngOnDestroy(): void {
    this.download?.unsubscribe();
    if (this.url) URL.revokeObjectURL(this.url);
  }

  get megabytes(): string {
    return `${Math.max(this.attachment.size_bytes / 1024 ** 2, 0.1).toFixed(1)} MB`;
  }

  load(): void {
    this.loading = true;
    this.failed = false;
    this.download = this.chat.getFile(this.messageId).subscribe({
      next: file => {
        this.url = URL.createObjectURL(file);
        this.loading = false;
      },
      error: () => {
        this.loading = false;
        this.failed = true;
      },
    });
  }
}
