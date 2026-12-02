import { useRef, useState, type JSX } from "react"
import type { AnswerOption, AnswerQuestion } from "@shared/types"

export interface AnswerButtonsProps {
  question: AnswerQuestion
  label: string
  disabled: boolean
  chosenId: string | null
  onTap: (option: AnswerOption) => void
}

export function AnswerButtons({
  question,
  label,
  disabled,
  chosenId,
  onTap,
}: AnswerButtonsProps): JSX.Element {
  const tappedRef = useRef<boolean>(false)
  const prevQuestionRef = useRef<AnswerQuestion>(question)
  const [lockedForQuestion, setLockedForQuestion] = useState<AnswerQuestion | null>(null)

  if (prevQuestionRef.current !== question) {
    prevQuestionRef.current = question
    tappedRef.current = false
  }

  const isLocked = disabled || tappedRef.current || lockedForQuestion === question

  const handleClick = (option: AnswerOption) => {
    if (disabled || tappedRef.current) return
    tappedRef.current = true
    setLockedForQuestion(question)
    onTap(option)
  }

  return (
    <div className="mt-2">
      <div
        role="group"
        aria-label={label}
        className="flex flex-wrap gap-2"
      >
        {question.options.map((option) => {
          const isChosen = chosenId === option.id
          return (
            <button
              key={option.id}
              type="button"
              data-option-id={option.id}
              aria-disabled={isLocked ? "true" : "false"}
              aria-pressed={isChosen ? "true" : "false"}
              onClick={() => handleClick(option)}
              className="flex-1 basis-36 min-h-9 [@media(pointer:coarse)]:min-h-11 px-3 py-1.5 rounded-xl text-xs font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#48F6C1]"
              style={{
                background: isChosen ? "rgba(72, 246, 193, 0.14)" : "rgba(19, 46, 60, 0.9)",
                border: isChosen
                  ? "2px solid #48F6C1"
                  : "1px solid rgba(28, 70, 89, 0.5)",
                color: isChosen ? "#48F6C1" : "#E2F1F5",
                opacity: isLocked && !isChosen ? 0.55 : 1,
                cursor: isLocked ? "default" : "pointer",
                fontWeight: isChosen ? 600 : 500,
              }}
            >
              {isChosen && (
                <span aria-hidden="true" className="mr-1">
                  ✓
                </span>
              )}
              {option.label}
            </button>
          )
        })}
      </div>
      <p className="mt-1.5 text-xs" style={{ color: "#7AA0B0" }}>
        Or type your own answer.
      </p>
    </div>
  )
}
