import type { ReactNode, RefObject } from 'react'
import { X } from 'lucide-react'
import { AlertDialog, Dialog } from 'radix-ui'
import { Button } from './button'

export function Modal({ title, description, open, onOpenChange, children, trigger, restoreFocus, initialFocus }: {
  title: string
  description: string
  open: boolean
  onOpenChange: (open: boolean) => void
  initialFocus?: RefObject<HTMLElement | null>
  children: ReactNode
  trigger?: ReactNode
  restoreFocus?: () => void
}) {
  return <Dialog.Root open={open} onOpenChange={onOpenChange}>
    {trigger && <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>}
    <Dialog.Portal>
      <Dialog.Overlay className="overlay" />
      <Dialog.Content className="dialog" onOpenAutoFocus={(event) => {
        if (initialFocus?.current) {
          event.preventDefault()
          initialFocus.current.focus()
        }
      }} onCloseAutoFocus={(event) => {
        if (restoreFocus) {
          event.preventDefault()
          restoreFocus()
        }
      }}>
        <div className="dialog-heading">
          <Dialog.Title>{title}</Dialog.Title>
          <Dialog.Close asChild><Button variant="ghost" size="icon" aria-label="Close dialog"><X size={19} /></Button></Dialog.Close>
        </div>
        <Dialog.Description className="muted">{description}</Dialog.Description>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

export function Confirm({ title, description, open, onOpenChange, onConfirm, action, trigger, restoreFocus }: {
  title: string
  description: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
  action: string
  trigger?: ReactNode
  restoreFocus?: () => void
}) {
  return <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
    {trigger && <AlertDialog.Trigger asChild>{trigger}</AlertDialog.Trigger>}
    <AlertDialog.Portal>
      <AlertDialog.Overlay className="overlay" />
      <AlertDialog.Content className="dialog" onCloseAutoFocus={(event) => {
        if (restoreFocus) {
          event.preventDefault()
          restoreFocus()
        }
      }}>
        <AlertDialog.Title>{title}</AlertDialog.Title>
        <AlertDialog.Description className="muted">{description}</AlertDialog.Description>
        <div className="dialog-actions">
          <AlertDialog.Cancel asChild><Button>Cancel</Button></AlertDialog.Cancel>
          <AlertDialog.Action asChild><Button variant="danger" onClick={onConfirm}>{action}</Button></AlertDialog.Action>
        </div>
      </AlertDialog.Content>
    </AlertDialog.Portal>
  </AlertDialog.Root>
}
