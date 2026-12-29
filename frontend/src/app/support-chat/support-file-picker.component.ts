import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';

/** Botones para adjuntar y la lista de lo que se va a mandar. */
@Component({
  selector: 'app-support-file-picker',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './support-file-picker.component.html',
  styleUrls: ['./support-file-picker.component.css'],
})
export class SupportFilePickerComponent {
  @Input() files: File[] = [];
  @Input() isPhone = false;
  @Input() disabled = false;
  @Input() offerPhone = false;
  @Output() readonly picked = new EventEmitter<File[]>();
  @Output() readonly phoneRequested = new EventEmitter<void>();
  @Output() readonly removed = new EventEmitter<number>();

  onPick(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.picked.emit(Array.from(input.files ?? []));
    // Permite volver a elegir el mismo archivo.
    input.value = '';
  }
}
