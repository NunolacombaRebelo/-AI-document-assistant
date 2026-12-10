import type { ComponentProps } from 'react'
import { Slot } from 'radix-ui'
import { cva } from 'class-variance-authority'
import { cn } from '@/lib/utils'

const buttonVariants = cva('button', {
  variants: {
    variant: {
      primary: 'button-primary',
      secondary: 'button-secondary',
      ghost: 'button-ghost',
      danger: 'button-danger',
    },
    size: { default: 'button-default', icon: 'button-icon', compact: 'button-compact' },
  },
  defaultVariants: { variant: 'secondary', size: 'default' },
})

type ButtonProps = ComponentProps<'button'> & {
  asChild?: boolean
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
  size?: 'default' | 'icon' | 'compact'
}

export function Button({ asChild, variant, size, className, type, ...props }: ButtonProps) {
  const Component = asChild ? Slot.Root : 'button'
  return <Component type={asChild ? undefined : type ?? 'button'} className={cn(buttonVariants({ variant, size }), className)} {...props} />
}
