import { useEffect, useRef, useState } from "react"
import { DownloadSimple, Image as ImageIcon } from "@phosphor-icons/react"
import { toast } from "sonner"
import { AppHeader } from "@/components/AppHeader"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import "./background.css"

const MAX_FILE_SIZE = 20 * 1024 * 1024
const ACCEPTED_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]

type BackgroundJob = {
  status: "queued" | "processing" | "completed" | "error"
  progress: number
  message: string
  preview_url?: string
  download_url?: string
  width?: number
  height?: number
}

async function readApiResponse<T>(response: Response): Promise<T> {
  const body = await response.text()
  try {
    return JSON.parse(body) as T
  } catch {
    throw new Error(`The server returned an unexpected response (${response.status}).`)
  }
}

function isAcceptedImage(file: File) {
  const extension = file.name.split(".").pop()?.toLowerCase() || ""
  return file.type.startsWith("image/") && ACCEPTED_EXTENSIONS.includes(extension)
}

export function BackgroundRemoverPage() {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [originalPreview, setOriginalPreview] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<BackgroundJob | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [isUploading, setIsUploading] = useState(false)

  const [view, setView] = useState<"loading" | "before" | "after" | "unavailable">("loading")

  useEffect(() => () => {
    if (originalPreview) URL.revokeObjectURL(originalPreview)
  }, [originalPreview])

  useEffect(() => {
    if (!jobId || job?.status === "completed" || job?.status === "error") return

    let cancelled = false
    let timeout: number
    const poll = async () => {
      try {
        const response = await fetch(`/api/background-remover/status/${jobId}`)
        const nextJob = await readApiResponse<BackgroundJob>(response)
        if (!response.ok) throw new Error(nextJob.message || "Could not check background removal progress.")
        if (cancelled) return
        setJob(nextJob)
        if (nextJob.status === "completed") {
          return
        }
        if (nextJob.status === "error") {
          toast.error(nextJob.message)
          return
        }
        timeout = window.setTimeout(poll, 900)
      } catch (error) {
        if (cancelled) return
        const message = error instanceof Error ? error.message : "Could not check background removal progress."
        setJob({ status: "error", progress: 0, message })
        toast.error(message)
      }
    }

    timeout = window.setTimeout(poll, 500)
    return () => {
      cancelled = true
      window.clearTimeout(timeout)
    }
  }, [jobId, job?.status])

  const chooseFile = (file: File) => {
    if (!isAcceptedImage(file)) {
      toast.error("Use a JPG, PNG, or WebP image.")
      return
    }
    if (file.size > MAX_FILE_SIZE) {
      toast.error("Images must be 20 MB or smaller.")
      return
    }
    setView("loading")
    setSelectedFile(file)
    setOriginalPreview(URL.createObjectURL(file))
    setJobId(null)
    setJob(null)
  }

  const reset = () => {
    setSelectedFile(null)
    setOriginalPreview(null)
    setJobId(null)
    setJob(null)
    setIsUploading(false)
    if (fileInputRef.current) fileInputRef.current.value = ""
  }

  const removeBackground = async () => {
    if (!selectedFile || isUploading) return
    setJobId(null)
    setIsUploading(true)
    setJob({ status: "queued", progress: 3, message: "Preparing your image…" })
    try {
      const form = new FormData()
      form.append("image", selectedFile)
      const response = await fetch("/api/background-remover", { method: "POST", body: form })
      const payload = await readApiResponse<{ status: string; job_id?: string; message?: string }>(response)
      if (!response.ok || !payload.job_id) {
        throw new Error(payload.message || "Could not start background removal.")
      }
      setJobId(payload.job_id)
      setJob({ status: "queued", progress: 5, message: "Your image is queued." })
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not start background removal."
      setJob({ status: "error", progress: 0, message })
      toast.error(message)
    } finally {
      setIsUploading(false)
    }
  }

  const isProcessing = isUploading || job?.status === "queued" || job?.status === "processing"
  const result = job?.status === "completed" ? job : null
  const ready = view === "before" || view === "after"
  const after = view === "after"

  return (
    <div className="mx-auto w-full max-w-3xl space-y-5">
      <AppHeader />

      <main className="space-y-5 pb-8">
        {!selectedFile ? (
          <Card
            className={`cursor-pointer gap-4 border-2 border-dashed p-8 text-center transition-colors sm:p-10 ${isDragging ? "border-foreground bg-muted/60" : "hover:border-muted-foreground"}`}
            role="button"
            tabIndex={0}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault()
                fileInputRef.current?.click()
              }
            }}
            onClick={() => fileInputRef.current?.click()}
            onDragEnter={(event) => { event.preventDefault(); setIsDragging(true) }}
            onDragOver={(event) => event.preventDefault()}
            onDragLeave={(event) => { event.preventDefault(); setIsDragging(false) }}
            onDrop={(event) => {
              event.preventDefault()
              setIsDragging(false)
              const file = event.dataTransfer.files[0]
              if (file) chooseFile(file)
            }}
          >
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-foreground text-background">
              <ImageIcon size={34} weight="bold" />
            </div>
            <div className="space-y-1">
              <h1 className="text-xl font-semibold">Background Remover</h1>
              <p className="font-medium">Drop an image here or click to browse</p>
              <p className="text-sm text-muted-foreground">JPG, PNG, or WebP up to 20 MB</p>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) chooseFile(file)
              }}
            />
          </Card>
        ) : (
          <section className="mk-compare" aria-label="Background removal">
            <div className="mk-compare-row">
              <button type="button" className="mk-reset" onClick={reset} disabled={isProcessing}>
                New image
              </button>
              <div className="mk-switch" role="group" aria-label="Compare background">
                <button type="button" aria-pressed={!after} onClick={() => setView("before")} disabled={!ready}>
                  Before
                </button>
                <button type="button" aria-pressed={after} onClick={() => setView("after")} disabled={!ready}>
                  After
                </button>
              </div>
            </div>

            {originalPreview && (
              <div className="mk-checkerboard" role="img"
                aria-label={(after ? "Background removed from " : "Original image, ") + selectedFile.name}>
                <div className="mk-images" data-after={after}>
                  <img src={originalPreview} alt="" draggable={false} />
                  {result?.preview_url && (
                    <img className="mk-cutout" alt="" draggable={false} src={result.preview_url}
                      onLoad={() => setView("after")} onError={() => setView("unavailable")} />
                  )}
                </div>
              </div>
            )}

            {job?.status === "error" && <p role="alert" className="text-sm text-destructive">{job.message}</p>}
            {result && (!result.preview_url || view === "unavailable") && (
              <p role="alert" className="text-sm text-muted-foreground">
                Preview unavailable. You can still download the transparent PNG.
              </p>
            )}

            {isProcessing && job ? (
              <div className="mk-working" role="status">
                <div className="mk-compare-row">
                  <span>{job.message}</span>
                  <span>{Math.round(job.progress)}%</span>
                </div>
                <progress max={100} value={job.progress} aria-label="Removing background" />
              </div>
            ) : (
              <div className="mk-compare-row">
                <div className="mk-file">
                  <span title={selectedFile.name}>{selectedFile.name}</span>
                  {result?.width && result.height && <small>{result.width} × {result.height} px</small>}
                </div>
                {result?.download_url ? (
                  <Button asChild>
                    <a href={result.download_url} download>
                      <DownloadSimple size={18} weight="bold" />
                      Download PNG
                    </a>
                  </Button>
                ) : (
                  <Button onClick={removeBackground}>Remove Background</Button>
                )}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  )
}
