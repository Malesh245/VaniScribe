import { AudioLines } from "lucide-react";

export function Header() {
  return (
    <header className="app-header">
      <div className="header-inner">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true">
            <AudioLines size={18} strokeWidth={1.5} />
          </div>
          <div className="brand-copy">
            <div className="brand-title-row">
              <h1>VaniScribe</h1>
              <span className="brand-tag">हिन्दी + English</span>
            </div>
            <p className="brand-subtitle">
              Multilingual Whisper speech desk with PostgreSQL history
            </p>
          </div>
        </div>
      </div>
    </header>
  );
}
