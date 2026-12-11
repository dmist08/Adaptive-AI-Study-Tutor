import React from 'react';
import { BookOpen, Check, ChevronLeft, ChevronRight, Copy, ExternalLink, FileText, Quote, X, ZoomIn, ZoomOut } from 'lucide-react';

const symbols = {
  menu_book: BookOpen,
  open_in_new: ExternalLink,
  zoom_out: ZoomOut,
  zoom_in: ZoomIn,
  close: X,
  format_quote: Quote,
  check: Check,
  content_copy: Copy,
  picture_as_pdf: FileText,
  chevron_left: ChevronLeft,
  chevron_right: ChevronRight,
};

export default function Icon({ name, className, style }) {
  const Symbol = symbols[name];
  return Symbol ? <Symbol size="1em" className={className} style={{ display: 'inline-block', ...style }} aria-hidden="true" /> : null;
}
