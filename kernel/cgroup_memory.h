// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

// Optional Linux cgroup-v2 memory interface, documented at
// https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-interface-files .
// Inactive file pages are a bounded estimate of reclaimable cache, not a promise
// that every byte can be reclaimed. Unsupported or unreadable levels are ignored.

#include <algorithm>
#include <cstdint>
#include <functional>
#include <string>
#include <string_view>

namespace idroid::cgroup_memory {

struct Availability {
  uint64_t total_bytes;
  uint64_t available_bytes;
  bool limited;
  bool known;
};

using ReadFile = std::function<bool(const std::string&, std::string*)>;

inline bool parse_number(std::string_view s, uint64_t* out) {
  while (!s.empty() && (s.back() == '\n' || s.back() == '\r' || s.back() == ' ' || s.back() == '\t')) s.remove_suffix(1);
  while (!s.empty() && (s.front() == ' ' || s.front() == '\t')) s.remove_prefix(1);
  if (!out || s.empty()) return false;
  uint64_t value = 0;
  for (char c : s) {
    if (c < '0' || c > '9') return false;
    const uint64_t digit = static_cast<uint64_t>(c - '0');
    if (value > (UINT64_MAX - digit) / 10) return false;
    value = value * 10 + digit;
  }
  *out = value;
  return true;
}

inline bool cgroup_v2_path(std::string_view contents, std::string* path) {
  if (!path) return false;
  size_t pos = 0;
  while (pos < contents.size()) {
    size_t end = contents.find('\n', pos);
    if (end == std::string_view::npos) end = contents.size();
    std::string_view line = contents.substr(pos, end - pos);
    if (line.substr(0, 3) == "0::") {
      std::string_view p = line.substr(3);
      if (p.empty() || p.front() != '/') return false;
      size_t at = 1;
      while (at <= p.size()) {
        size_t slash = p.find('/', at);
        if (slash == std::string_view::npos) slash = p.size();
        auto component = p.substr(at, slash - at);
        if (component == ".." || component == ".") return false;
        if (slash == p.size()) break;
        at = slash + 1;
      }
      *path = std::string(p);
      return true;
    }
    pos = end + 1;
  }
  return false;
}

inline bool stat_inactive(std::string_view contents, uint64_t* value) {
  size_t pos = 0;
  while (pos < contents.size()) {
    size_t end = contents.find('\n', pos);
    if (end == std::string_view::npos) end = contents.size();
    auto line = contents.substr(pos, end - pos);
    constexpr std::string_view key = "inactive_file ";
    if (line.substr(0, key.size()) == key) return parse_number(line.substr(key.size()), value);
    pos = end + 1;
  }
  return false;
}

inline Availability sample(uint64_t host_total_bytes, uint64_t host_available_bytes,
                           std::string_view proc_cgroup, const std::string& cgroup_root,
                           const ReadFile& read_file) {
  Availability result{host_total_bytes, host_available_bytes, false, false};
  std::string leaf;
  if (!read_file || cgroup_root.empty() || cgroup_root.back() == '/' ||
      !cgroup_v2_path(proc_cgroup, &leaf)) return result;

  const std::string relative = leaf == "/" ? "" : leaf.substr(1);
  std::string dir = cgroup_root + (relative.empty() ? "" : "/" + relative);
  bool have_level = false;
  uint64_t effective_total = host_total_bytes;
  uint64_t effective_available = host_available_bytes;
  for (;;) {
    std::string max_text, current_text, stat_text;
    uint64_t limit = 0, current = 0, inactive = 0;
    const bool got_max = read_file(dir + "/memory.max", &max_text);
    while (!max_text.empty() && (max_text.back() == '\n' || max_text.back() == '\r' || max_text.back() == ' ' || max_text.back() == '\t')) max_text.pop_back();
    const bool unlimited = got_max && max_text == "max";
    const bool valid_limit = got_max && (unlimited || parse_number(max_text, &limit));
    const bool got_current = read_file(dir + "/memory.current", &current_text) &&
                             parse_number(current_text, &current);
    const bool got_stat = read_file(dir + "/memory.stat", &stat_text) &&
                          stat_inactive(stat_text, &inactive);
    if (valid_limit && !unlimited && got_current) {
      const uint64_t reclaimable = got_stat ? std::min(current, inactive) : 0;
      const uint64_t working = current - reclaimable;
      const uint64_t available = limit > working ? std::min(limit - working, limit) : 0;
      if (!have_level || limit < effective_total) effective_total = limit;
      if (!have_level || available < effective_available) effective_available = available;
      have_level = true;
    }
    if (dir == cgroup_root) break;
    size_t slash = dir.find_last_of('/');
    if (slash == std::string::npos || dir.size() <= cgroup_root.size()) break;
    dir.resize(slash);
    if (dir.size() < cgroup_root.size() ||
        dir.compare(0, cgroup_root.size(), cgroup_root) != 0) break;
    if (dir.size() > cgroup_root.size() && dir[cgroup_root.size()] != '/') break;
  }
  if (have_level) {
    result.total_bytes = std::min(host_total_bytes, effective_total);
    result.available_bytes = std::min(host_available_bytes, effective_available);
    result.limited = result.total_bytes < host_total_bytes ||
                     result.available_bytes < host_available_bytes;
    result.known = true;
  }
  return result;
}

}  // namespace idroid::cgroup_memory
