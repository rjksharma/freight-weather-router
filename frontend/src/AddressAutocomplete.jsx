import React, { useEffect, useRef, useState } from "react";

export default function AddressAutocomplete({
  label,
  value,
  onChange,
  placeholder,
  apiBase,
}) {
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const wrapperRef = useRef(null);

  useEffect(() => {
    const onDocClick = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    const trimmed = (value || "").trim();
    if (!open || trimmed.length < 2) {
      setSuggestions([]);
      return;
    }

    let active = true;
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await fetch(
          `${apiBase}/suggest/?q=${encodeURIComponent(trimmed)}`
        );
        if (!res.ok) return;
        const json = await res.json();
        if (active) setSuggestions(json.suggestions || []);
      } catch {
        // Ignore transient lookup failures while typing
      } finally {
        if (active) setLoading(false);
      }
    }, 280);

    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [value, open, apiBase]);

  const pickSuggestion = (item) => {
    onChange(item.short_label || item.label);
    setSuggestions([]);
    setOpen(false);
  };

  return (
    <div className="field-group" ref={wrapperRef}>
      <label>
        {label}
        <input
          type="text"
          value={value}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            onChange(e.target.value);
            setOpen(true);
          }}
          placeholder={placeholder}
          autoComplete="off"
          required
        />
      </label>

      {open && (loading || suggestions.length > 0) && (
        <ul className="suggest-menu" role="listbox">
          {loading && suggestions.length === 0 ? (
            <li className="suggest-hint">Looking up matches...</li>
          ) : (
            suggestions.map((item, idx) => (
              <li
                key={`${item.lat}-${item.lon}-${idx}`}
                className="suggest-row"
                onMouseDown={(e) => {
                  e.preventDefault();
                  pickSuggestion(item);
                }}
              >
                <div className="suggest-title">{item.short_label}</div>
                <div className="suggest-detail">{item.label}</div>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
