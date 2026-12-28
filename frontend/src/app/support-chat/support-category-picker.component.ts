import { CommonModule } from '@angular/common';
import { Component, ElementRef, EventEmitter, Input, OnChanges, Output, ViewChild } from '@angular/core';

import { SupportClassification } from './support-chat.service';

interface CategoryChoice {
  name: string;
  /** null: todavía tiene opciones adentro. */
  id: number | null;
}

/** Elige una categoría bajando un nivel a la vez. */
@Component({
  selector: 'app-support-category-picker',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './support-category-picker.component.html',
  styleUrls: ['./support-category-picker.component.css'],
})
export class SupportCategoryPickerComponent implements OnChanges {
  @Input() options: SupportClassification[] = [];
  @Input() value: number | null = null;
  @Output() readonly valueChange = new EventEmitter<number | null>();

  @ViewChild('list') private list?: ElementRef<HTMLElement>;

  /** Niveles por los que ya bajó. */
  route: string[] = [];
  choices: CategoryChoice[] = [];

  ngOnChanges(): void {
    this.updateChoices();
  }

  get selected(): SupportClassification | null {
    return this.options.find(option => option.id === this.value) ?? null;
  }

  choose(choice: CategoryChoice): void {
    if (choice.id !== null) {
      this.valueChange.emit(choice.id);
      return;
    }
    this.goTo([...this.route, choice.name]);
    // Con una sola opción no hay nada que elegir.
    if (this.choices.length === 1) this.choose(this.choices[0]);
  }

  /** Conserva los primeros ``depth`` niveles. */
  back(depth: number): void {
    this.goTo(this.route.slice(0, depth));
  }

  change(): void {
    // Se abre donde estaba: casi siempre la correcta está al lado.
    this.route = this.selected?.path.slice(0, -1) ?? [];
    this.valueChange.emit(null);
  }

  private goTo(route: string[]): void {
    this.route = route;
    this.updateChoices();
    this.list?.nativeElement.focus();
    if (this.list) this.list.nativeElement.scrollTop = 0;
  }

  private updateChoices(): void {
    const depth = this.route.length;
    const groups = new Set<string>();
    this.choices = [];
    for (const { id, path } of this.options) {
      if (!this.route.every((name, level) => path[level] === name)) continue;
      const name = path[depth];
      if (path.length === depth + 1) {
        this.choices.push({ name, id });
      } else if (path.length > depth + 1 && !groups.has(name)) {
        groups.add(name);
        this.choices.push({ name, id: null });
      }
    }
  }
}
