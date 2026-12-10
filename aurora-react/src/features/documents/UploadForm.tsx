import { useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm, Controller } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { FileUp, LoaderCircle, Upload } from 'lucide-react'
import { z } from 'zod'
import { Button } from '@/components/ui/button'
import { api, apiErrorMessage } from '@/lib/api'
import { documentsKey } from './queries'

const uploadSchema = z.object({
  file: z.file().nullable().refine((file) => file !== null && file.size > 0 && /\.pdf$/i.test(file.name), 'Choose a non-empty PDF.'),
})

export function UploadForm() {
  const queryClient = useQueryClient()
  const fileInput = useRef<HTMLInputElement>(null)
  const { control, handleSubmit, reset, formState } = useForm({
    resolver: zodResolver(uploadSchema),
    defaultValues: { file: null },
  })
  const { mutate, reset: resetUpload, data, error, isPending } = useMutation({
    mutationFn: api.upload,
    retry: false,
    onSuccess: (document) => {
      reset()
      if (fileInput.current) fileInput.current.value = ''
      queryClient.setQueryData(documentsKey, (current: { documents: typeof document[] } | undefined) =>
        current ? { documents: [document, ...current.documents.filter((item) => item.id !== document.id)] } : current)
      return queryClient.invalidateQueries({ queryKey: documentsKey })
    },
  })

  return <form className="upload-form" onSubmit={(event) => void handleSubmit(({ file }) => {
    if (file && !isPending) mutate(file)
  })(event)}>
    <span className="feature-icon"><FileUp size={24} /></span>
    <div className="upload-content">
      <label htmlFor="pdf-upload">Upload a PDF</label>
      <p className="muted" id="upload-hint">Add a PDF with selectable text, then index it from the library.</p>
      <Controller name="file" control={control} render={({ field }) => <input
        id="pdf-upload"
        className="file-input"
        type="file"
        accept=".pdf,application/pdf"
        disabled={isPending}
        name={field.name}
        aria-invalid={Boolean(formState.errors.file)}
        aria-describedby={formState.errors.file ? 'upload-hint upload-error' : 'upload-hint'}
        ref={(element) => { field.ref(element); fileInput.current = element }}
        onBlur={field.onBlur}
        onChange={(event) => {
          resetUpload()
          field.onChange(event.target.files?.[0] ?? null)
        }}
      />} />
      {formState.errors.file && <p id="upload-error" role="alert" className="danger-text">{formState.errors.file.message}</p>}
      {error && <p role="alert" className="danger-text">{apiErrorMessage(error, 'upload')}</p>}
      {data && !isPending && <p role="status" className={data.status === 'error' ? 'danger-text' : 'index-success'}>
        {data.status === 'error' ? 'PDF uploaded. Text extraction failed.' : 'PDF uploaded. It’s ready to index.'}
      </p>}
    </div>
    <Button type="submit" variant="primary" disabled={isPending}>
      {isPending ? <LoaderCircle className="spinner" size={17} /> : <Upload size={17} />}
      {isPending ? 'Uploading…' : 'Upload PDF'}
    </Button>
  </form>
}
