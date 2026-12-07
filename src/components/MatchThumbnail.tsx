import { useState } from 'react';
import { Radio } from 'lucide-react';

interface MatchThumbnailProps {
  src?: string;
  alt: string;
  category?: string;
  className?: string;
}

export function MatchThumbnail({ src, alt, category = 'sports', className = 'w-full h-36' }: MatchThumbnailProps) {
  const [failed, setFailed] = useState(false);

  if (!src || failed) {
    return (
      <div
        className={`${className} flex flex-col items-center justify-center bg-gradient-to-br from-slate-800 via-slate-900 to-teal-950 text-slate-200 px-3 text-center select-none`}
      >
        <Radio className="w-5 h-5 text-teal-400 mb-1.5" />
        <span className="text-xs font-medium tracking-wide text-slate-300 line-clamp-1">{category}</span>
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={alt}
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className={`${className} object-cover bg-slate-900`}
    />
  );
}
