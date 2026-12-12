import { type ReactNode } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { cn } from './navigation/styles';

export interface SlideOverDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  title: string;
  subtitle?: ReactNode;
  badge?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** Right-aligned slide-over inspection drawer built on Radix Dialog for accessible focus management. */
export function SlideOverDrawer({
  isOpen,
  onClose,
  title,
  subtitle,
  badge,
  footer,
  children,
  className,
}: SlideOverDrawerProps) {
  return (
    <Dialog.Root open={isOpen} onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="cp-drawer-overlay" />
        <Dialog.Content className={cn('cp-drawer-content', className)}>
          <header className="cp-drawer-header">
            <div className="cp-drawer-heading">
              <div className="cp-drawer-title-row">
                <Dialog.Title className="cp-drawer-title">{title}</Dialog.Title>
                {badge}
              </div>
              {subtitle && <Dialog.Description className="cp-drawer-subtitle">{subtitle}</Dialog.Description>}
            </div>
            <Dialog.Close asChild>
              <button type="button" className="icon-button" aria-label="Close details">
                <X size={18} />
              </button>
            </Dialog.Close>
          </header>
          <div className="cp-drawer-body">{children}</div>
          {footer && <footer className="cp-drawer-footer">{footer}</footer>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
