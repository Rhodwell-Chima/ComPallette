import { useEffect, useId, useMemo, useRef, useState } from 'react';
import * as Popover from '@radix-ui/react-popover';
import { Check, ChevronDown, Search } from 'lucide-react';
import { useFormField } from './FormField';
import { cn } from '../navigation/styles';

export type ComboboxDotTone = 'online' | 'stale' | 'offline' | 'warning' | 'neutral';

export interface ComboboxOption {
  value: string;
  label: string;
  meta?: string;
  badge?: string;
  statusTone?: ComboboxDotTone;
  statusLabel?: string;
  disabled?: boolean;
  keywords?: string;
}

export interface ComboboxProps {
  options: ComboboxOption[];
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  disabled?: boolean;
  required?: boolean;
  id?: string;
  'aria-label'?: string;
  className?: string;
}

/** Searchable operator combobox with live status dots, keyboard navigation, and FormField wiring. */
export function Combobox({
  options,
  value,
  onChange,
  placeholder = 'Select an option',
  searchPlaceholder = 'Filter options…',
  emptyText = 'No matching items',
  disabled: propDisabled,
  required: propRequired,
  id: propId,
  'aria-label': ariaLabel,
  className,
}: ComboboxProps) {
  const field = useFormField();
  const fallbackId = useId();
  const listboxId = useId();
  const id = propId ?? field?.id ?? fallbackId;
  const disabled = propDisabled !== undefined ? propDisabled : field?.disabled;
  const required = propRequired !== undefined ? propRequired : field?.required;
  const hasError = Boolean(field?.error);

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [highlightedIndex, setHighlightedIndex] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const selected = useMemo(
    () => options.find((opt) => opt.value === value),
    [options, value],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((opt) => {
      const haystack = [opt.label, opt.meta, opt.badge, opt.keywords].filter(Boolean).join(' ').toLowerCase();
      return haystack.includes(q);
    });
  }, [options, query]);

  useEffect(() => {
    field?.setHasValue(Boolean(value));
  }, [value, field]);

  useEffect(() => {
    if (!open) {
      setQuery('');
      return;
    }
    const selectedIdx = filtered.findIndex((opt) => opt.value === value && !opt.disabled);
    setHighlightedIndex(selectedIdx >= 0 ? selectedIdx : 0);
    const frame = requestAnimationFrame(() => searchInputRef.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (highlightedIndex >= filtered.length) {
      setHighlightedIndex(Math.max(0, filtered.length - 1));
    }
  }, [filtered.length, highlightedIndex]);

  const commit = (option: ComboboxOption) => {
    if (option.disabled) return;
    onChange(option.value);
    field?.setHasValue(Boolean(option.value));
    field?.setTouched(true);
    setOpen(false);
    requestAnimationFrame(() => triggerRef.current?.focus());
  };

  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      if (filtered.length > 0) {
        setHighlightedIndex((prev) => (prev + 1) % filtered.length);
      }
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (filtered.length > 0) {
        setHighlightedIndex((prev) => (prev - 1 + filtered.length) % filtered.length);
      }
    } else if (event.key === 'Home' && open && filtered.length > 0) {
      event.preventDefault();
      setHighlightedIndex(0);
    } else if (event.key === 'End' && open && filtered.length > 0) {
      event.preventDefault();
      setHighlightedIndex(filtered.length - 1);
    } else if (event.key === 'Enter' && open) {
      const target = filtered[highlightedIndex];
      if (target && !target.disabled) {
        event.preventDefault();
        commit(target);
      }
    } else if (event.key === 'Escape' && open) {
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    }
  };

  return (
    <Popover.Root open={open} onOpenChange={(next) => { if (!disabled) setOpen(next); }}>
      <Popover.Trigger asChild>
        <button
          ref={triggerRef}
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-haspopup="listbox"
          aria-required={required || undefined}
          aria-invalid={hasError ? 'true' : undefined}
          aria-label={ariaLabel}
          aria-describedby={[field?.descriptionId, field?.errorId].filter(Boolean).join(' ') || undefined}
          disabled={disabled}
          onKeyDown={handleKeyDown}
          onFocus={() => field?.setIsFocused(true)}
          onBlur={() => {
            field?.setIsFocused(false);
            field?.setTouched(true);
          }}
          className={cn(
            'cp-combobox-trigger',
            hasError && 'has-error',
            !selected && 'is-placeholder',
            className,
          )}
        >
          <span className="cp-combobox-value">
            {selected?.statusTone && (
              <span
                className={cn('cp-status-dot', `cp-status-dot--${selected.statusTone}`)}
                title={selected.statusLabel}
                aria-hidden="true"
              />
            )}
            <span className="cp-combobox-label">{selected ? selected.label : placeholder}</span>
            {selected?.meta && <span className="cp-combobox-trigger-meta">{selected.meta}</span>}
          </span>
          <ChevronDown size={14} className="cp-combobox-chevron" aria-hidden="true" />
        </button>
      </Popover.Trigger>

      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={4}
          collisionPadding={8}
          className="cp-combobox-popover"
          onKeyDown={handleKeyDown}
        >
          <div className="cp-combobox-search-row">
            <Search size={14} className="cp-combobox-search-icon" aria-hidden="true" />
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setHighlightedIndex(0);
              }}
              placeholder={searchPlaceholder}
              aria-label={searchPlaceholder}
              className="cp-combobox-search-input"
            />
          </div>
          <ul
            id={listboxId}
            role="listbox"
            className="cp-combobox-list"
            aria-label={ariaLabel ?? 'Options'}
          >
            {filtered.length === 0 ? (
              <li className="cp-combobox-empty" role="presentation">{emptyText}</li>
            ) : (
              filtered.map((option, index) => {
                const isSelected = option.value === value;
                const isHighlighted = index === highlightedIndex;
                return (
                  <li
                    key={option.value}
                    role="option"
                    aria-selected={isSelected}
                    aria-disabled={option.disabled || undefined}
                    data-highlighted={isHighlighted ? 'true' : undefined}
                    className={cn(
                      'cp-combobox-option',
                      isSelected && 'is-selected',
                      isHighlighted && 'is-highlighted',
                      option.disabled && 'is-disabled',
                    )}
                    onMouseEnter={() => setHighlightedIndex(index)}
                    onClick={() => commit(option)}
                  >
                    <span className="cp-combobox-option-main">
                      {option.statusTone && (
                        <span
                          className={cn('cp-status-dot', `cp-status-dot--${option.statusTone}`)}
                          title={option.statusLabel}
                          aria-hidden="true"
                        />
                      )}
                      <span className="cp-combobox-option-text">
                        <strong>{option.label}</strong>
                        {option.meta && <small>{option.meta}</small>}
                      </span>
                    </span>
                    <span className="cp-combobox-option-right">
                      {option.badge && <span className="cp-combobox-option-badge">{option.badge}</span>}
                      {isSelected && <Check size={14} className="cp-combobox-check" aria-hidden="true" />}
                    </span>
                  </li>
                );
              })
            )}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
