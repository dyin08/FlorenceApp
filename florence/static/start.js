try {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (tz) document.getElementById("tz").value = tz;
} catch (e) { /* keep the default zone */ }
