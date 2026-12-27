#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

/* Wire contracts: zwp_virtual_keyboard_v1 & zwlr_virtual_pointer_v1 (MIT). */

static const struct wl_interface *vk_keymap_types[] = {NULL, NULL, NULL};
static const struct wl_interface *vk_key_types[] = {NULL, NULL, NULL};
static const struct wl_interface *vk_mods_types[] = {NULL, NULL, NULL, NULL};

static const struct wl_message zwp_vk_requests[] = {
    {"keymap", "uhu", vk_keymap_types},
    {"key", "uuu", vk_key_types},
    {"modifiers", "uuuu", vk_mods_types},
    {"destroy", "", NULL},
};

static const struct wl_interface zwp_virtual_keyboard_v1_interface = {
    "zwp_virtual_keyboard_v1", 1, 4, zwp_vk_requests, 0, NULL,
};

static const struct wl_interface *vk_create_types[] = {
    &wl_seat_interface,
    &zwp_virtual_keyboard_v1_interface,
};

static const struct wl_message zwp_vk_mgr_requests[] = {
    {"create_virtual_keyboard", "on", vk_create_types},
};

static const struct wl_interface zwp_virtual_keyboard_manager_v1_interface = {
    "zwp_virtual_keyboard_manager_v1", 1, 1, zwp_vk_mgr_requests, 0, NULL,
};

static const struct wl_interface *vp_empty_types[] = {NULL, NULL, NULL, NULL, NULL};

static const struct wl_message zwlr_vp_requests[] = {
    {"motion", "uff", vp_empty_types},
    {"motion_absolute", "uuuuu", vp_empty_types},
    {"button", "uuu", vp_empty_types},
    {"axis", "uuf", vp_empty_types},
    {"frame", "", NULL},
    {"axis_source", "u", vp_empty_types},
    {"axis_stop", "uu", vp_empty_types},
    {"axis_discrete", "uufi", vp_empty_types},
    {"destroy", "", NULL},
};

static const struct wl_interface zwlr_virtual_pointer_v1_interface = {
    "zwlr_virtual_pointer_v1", 1, 9, zwlr_vp_requests, 0, NULL,
};

static const struct wl_interface *vp_create_types[] = {
    &wl_seat_interface,
    &zwlr_virtual_pointer_v1_interface,
};

static const struct wl_message zwlr_vp_mgr_requests[] = {
    {"create_virtual_pointer", "?on", vp_create_types},
    {"destroy", "", NULL},
};

static const struct wl_interface zwlr_virtual_pointer_manager_v1_interface = {
    "zwlr_virtual_pointer_manager_v1", 1, 2, zwlr_vp_mgr_requests, 0, NULL,
};

struct wl_state {
    struct wl_proxy *seat;
    struct wl_proxy *vk_mgr;
    struct wl_proxy *vp_mgr;
};

static void reg_global(void *data, struct wl_registry *reg, uint32_t name,
                       const char *iface, uint32_t version) {
    struct wl_state *st = (struct wl_state *)data;
    (void)version;
    if (strcmp(iface, "wl_seat") == 0 && !st->seat) {
        st->seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
    } else if (strcmp(iface, "zwp_virtual_keyboard_manager_v1") == 0 && !st->vk_mgr) {
        st->vk_mgr = wl_registry_bind(reg, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
    } else if (strcmp(iface, "zwlr_virtual_pointer_manager_v1") == 0 && !st->vp_mgr) {
        st->vp_mgr = wl_registry_bind(reg, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
    }
}

static void reg_remove(void *data, struct wl_registry *reg, uint32_t name) {
    (void)data;
    (void)reg;
    (void)name;
}

static const struct wl_registry_listener reg_listener = {
    .global = reg_global,
    .global_remove = reg_remove,
};

static uint32_t now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)((ts.tv_sec * 1000LL + ts.tv_nsec / 1000000LL) & 0xffffffff);
}

static void sleep_ms(int ms) {
    if (ms <= 0) return;
    struct timespec ts = {.tv_sec = ms / 1000, .tv_nsec = (ms % 1000) * 1000000L};
    nanosleep(&ts, NULL);
}

static int next_utf8(const char **p, uint32_t *cp) {
    const unsigned char *s = (const unsigned char *)(*p);
    if (!*s) return 0;
    if (s[0] < 0x80) {
        *cp = s[0];
        *p += 1;
        return 1;
    }
    if ((s[0] & 0xE0) == 0xC0 && (s[1] & 0xC0) == 0x80) {
        *cp = ((s[0] & 0x1F) << 6) | (s[1] & 0x3F);
        *p += 2;
        return 1;
    }
    if ((s[0] & 0xF0) == 0xE0 && (s[1] & 0xC0) == 0x80 && (s[2] & 0xC0) == 0x80) {
        *cp = ((s[0] & 0x0F) << 12) | ((s[1] & 0x3F) << 6) | (s[2] & 0x3F);
        *p += 3;
        return 1;
    }
    if ((s[0] & 0xF8) == 0xF0 && (s[1] & 0xC0) == 0x80 &&
        (s[2] & 0xC0) == 0x80 && (s[3] & 0xC0) == 0x80) {
        *cp = ((s[0] & 0x07) << 18) | ((s[1] & 0x3F) << 12) |
              ((s[2] & 0x3F) << 6) | (s[3] & 0x3F);
        *p += 4;
        return 1;
    }
    return -EINVAL;
}

static int find_keycode(struct xkb_keymap *keymap, xkb_keysym_t target,
                        uint32_t *evdev_code, uint32_t *shift_mask) {
    xkb_keycode_t min_kc = xkb_keymap_min_keycode(keymap);
    xkb_keycode_t max_kc = xkb_keymap_max_keycode(keymap);
    xkb_mod_index_t shift_idx = xkb_keymap_mod_get_index(keymap, XKB_MOD_NAME_SHIFT);
    for (xkb_keycode_t kc = min_kc; kc <= max_kc; kc++) {
        for (xkb_layout_index_t level = 0; level < 2; level++) {
            const xkb_keysym_t *syms = NULL;
            int n = xkb_keymap_key_get_syms_by_level(keymap, kc, 0, level, &syms);
            if (n > 0 && syms[0] == target) {
                *evdev_code = (uint32_t)(kc - 8);
                *shift_mask = (level == 1 && shift_idx != XKB_MOD_INVALID) ? (1U << shift_idx) : 0;
                return 0;
            }
        }
    }
    return -ENOENT;
}

static int mod_mask_from_str(struct xkb_keymap *keymap, const char *mods, uint32_t *out_mask) {
    *out_mask = 0;
    if (!mods || !*mods) return 0;
    char buf[256];
    snprintf(buf, sizeof(buf), "%s", mods);
    char *save = NULL;
    for (char *tok = strtok_r(buf, ",+ ", &save); tok; tok = strtok_r(NULL, ",+ ", &save)) {
        const char *xkb_name = NULL;
        if (strcasecmp(tok, "CTRL") == 0 || strcasecmp(tok, "CONTROL") == 0) {
            xkb_name = XKB_MOD_NAME_CTRL;
        } else if (strcasecmp(tok, "SHIFT") == 0) {
            xkb_name = XKB_MOD_NAME_SHIFT;
        } else if (strcasecmp(tok, "ALT") == 0 || strcasecmp(tok, "MOD1") == 0) {
            xkb_name = XKB_MOD_NAME_ALT;
        } else if (strcasecmp(tok, "SUPER") == 0 || strcasecmp(tok, "LOGO") == 0 ||
                   strcasecmp(tok, "MOD4") == 0) {
            xkb_name = XKB_MOD_NAME_LOGO;
        } else {
            return -EINVAL;
        }
        xkb_mod_index_t idx = xkb_keymap_mod_get_index(keymap, xkb_name);
        if (idx == XKB_MOD_INVALID) return -EINVAL;
        *out_mask |= (1U << idx);
    }
    return 0;
}

static int upload_keymap(struct wl_display *dpy, struct wl_proxy *vk, const char *kstr) {
    size_t len = strlen(kstr) + 1;
    int fd = memfd_create("oma-keymap", MFD_CLOEXEC);
    if (fd < 0) return -errno;
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, kstr + off, len - off);
        if (w < 0) {
            int err = -errno;
            close(fd);
            return err;
        }
        off += (size_t)w;
    }
    lseek(fd, 0, SEEK_SET);
    wl_proxy_marshal_flags(vk, 0, NULL, 1, 0, (uint32_t)1, fd, (uint32_t)len);
    int rc = wl_display_roundtrip(dpy);
    close(fd);
    return rc < 0 ? -EIO : 0;
}

static const char *map_key_alias(const char *name) {
    if (!name) return NULL;
    if (strcasecmp(name, "Enter") == 0) return "Return";
    if (strcasecmp(name, "Esc") == 0) return "Escape";
    if (strcasecmp(name, "Backspace") == 0) return "BackSpace";
    if (strcasecmp(name, "Space") == 0) return "space";
    if (strcasecmp(name, "Del") == 0) return "Delete";
    if (strcasecmp(name, "PgUp") == 0) return "Prior";
    if (strcasecmp(name, "PgDn") == 0) return "Next";
    if (strcasecmp(name, "ArrowUp") == 0) return "Up";
    if (strcasecmp(name, "ArrowDown") == 0) return "Down";
    if (strcasecmp(name, "ArrowLeft") == 0) return "Left";
    if (strcasecmp(name, "ArrowRight") == 0) return "Right";
    if (strcasecmp(name, "Win") == 0 || strcasecmp(name, "Super") == 0) return "Super_L";
    return name;
}

int oma_vk_dispatch(const char *mods, const char *keysym_name, const char *text, int interval_ms) {
    struct xkb_context *ctx = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    if (!ctx) return -ENOMEM;
    struct xkb_rule_names names = {.rules = NULL, .model = NULL, .layout = "us", .variant = NULL, .options = NULL};
    struct xkb_keymap *keymap = xkb_keymap_new_from_names(ctx, &names, XKB_KEYMAP_COMPILE_NO_FLAGS);
    if (!keymap) {
        xkb_context_unref(ctx);
        return -EINVAL;
    }

    char *kstr = xkb_keymap_get_as_string(keymap, XKB_KEYMAP_FORMAT_TEXT_V1);
    if (!kstr) {
        xkb_keymap_unref(keymap);
        xkb_context_unref(ctx);
        return -ENOMEM;
    }

    uint32_t codes[1024];
    uint32_t masks[1024];
    size_t count = 0;
    int prep_err = 0;

    if (text) {
        const char *p = text;
        uint32_t cp = 0;
        while (count < 1024) {
            int r = next_utf8(&p, &cp);
            if (r == 0) break;
            if (r < 0) { prep_err = r; break; }
            xkb_keysym_t sym = XKB_KEY_NoSymbol;
            if (cp == '\n') sym = XKB_KEY_Return;
            else if (cp == '\t') sym = XKB_KEY_Tab;
            else sym = xkb_utf32_to_keysym(cp);
            if (sym == XKB_KEY_NoSymbol) { prep_err = -ENOTSUP; break; }
            uint32_t kc = 0, sm = 0;
            if (find_keycode(keymap, sym, &kc, &sm) < 0) { prep_err = -ENOTSUP; break; }
            codes[count] = kc;
            masks[count] = sm;
            count++;
        }
        if (*p && count >= 1024) prep_err = -E2BIG;
    } else if (keysym_name) {
        const char *mapped = map_key_alias(keysym_name);
        xkb_keysym_t sym = xkb_keysym_from_name(mapped, XKB_KEYSYM_CASE_INSENSITIVE);
        if (sym == XKB_KEY_NoSymbol) prep_err = -EINVAL;
        uint32_t base_mask = 0, kc = 0, sm = 0;
        if (prep_err == 0) prep_err = mod_mask_from_str(keymap, mods, &base_mask);
        if (prep_err == 0) prep_err = find_keycode(keymap, sym, &kc, &sm);
        if (prep_err == 0) {
            codes[0] = kc;
            masks[0] = base_mask | sm;
            count = 1;
        }
    } else {
        prep_err = -EINVAL;
    }

    if (prep_err != 0 || count == 0) {
        free(kstr);
        xkb_keymap_unref(keymap);
        xkb_context_unref(ctx);
        return prep_err ? prep_err : -EINVAL;
    }

    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) {
        free(kstr);
        xkb_keymap_unref(keymap);
        xkb_context_unref(ctx);
        return -ECONNREFUSED;
    }

    struct wl_state st = {0};
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &reg_listener, &st);
    int rc = wl_display_roundtrip(dpy);
    int ret = 0;
    struct wl_proxy *vk = NULL;

    if (rc < 0 || !st.seat || !st.vk_mgr) {
        ret = -ENODEV;
        goto cleanup;
    }

    vk = wl_proxy_marshal_flags(st.vk_mgr, 0, &zwp_virtual_keyboard_v1_interface,
                                1, 0, st.seat, NULL);
    if (!vk) {
        ret = -EIO;
        goto cleanup;
    }

    ret = upload_keymap(dpy, vk, kstr);
    if (ret < 0) goto cleanup;

    for (size_t i = 0; i < count; i++) {
        wl_proxy_marshal_flags(vk, 2, NULL, 1, 0, masks[i], (uint32_t)0, (uint32_t)0, (uint32_t)0);
        for (uint32_t state = 1; ; state = 0) {
            wl_proxy_marshal_flags(vk, 1, NULL, 1, 0, now_ms(), codes[i], state);
            if (wl_display_roundtrip(dpy) < 0) {
                ret = -EIO;
                goto cleanup;
            }
            sleep_ms(interval_ms);
            if (state == 0) break;
        }
    }
    wl_proxy_marshal_flags(vk, 2, NULL, 1, 0, (uint32_t)0, (uint32_t)0, (uint32_t)0, (uint32_t)0);
    wl_display_roundtrip(dpy);
    sleep_ms(20);

cleanup:
    if (vk) {
        wl_proxy_marshal_flags(vk, 3, NULL, 1, WL_MARSHAL_FLAG_DESTROY);
        wl_display_roundtrip(dpy);
    }
    if (st.vk_mgr) wl_proxy_destroy(st.vk_mgr);
    if (st.vp_mgr) wl_proxy_destroy(st.vp_mgr);
    if (st.seat) wl_proxy_destroy(st.seat);
    wl_registry_destroy(reg);
    wl_display_disconnect(dpy);
    free(kstr);
    xkb_keymap_unref(keymap);
    xkb_context_unref(ctx);
    return ret;
}

int oma_vp_click(const char *button, int count) {
    uint32_t btn = 0;
    if (!button || count < 1 || count > 2) return -EINVAL;
    if (strcmp(button, "left") == 0) btn = 272;
    else if (strcmp(button, "right") == 0) btn = 273;
    else if (strcmp(button, "middle") == 0) btn = 274;
    else return -EINVAL;

    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return -ECONNREFUSED;

    struct wl_state st = {0};
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &reg_listener, &st);
    int rc = wl_display_roundtrip(dpy);
    int ret = 0;
    struct wl_proxy *vp = NULL;

    if (rc < 0 || !st.vp_mgr) {
        ret = -ENODEV;
        goto cleanup;
    }
    vp = wl_proxy_marshal_flags(st.vp_mgr, 0, &zwlr_virtual_pointer_v1_interface,
                                1, 0, NULL, NULL);
    if (!vp) {
        ret = -EIO;
        goto cleanup;
    }

    for (int i = 0; i < count; i++) {
        for (uint32_t state = 1; ; state = 0) {
            wl_proxy_marshal_flags(vp, 2, NULL, 1, 0, now_ms(), btn, state);
            wl_proxy_marshal_flags(vp, 4, NULL, 1, 0);
            if (wl_display_roundtrip(dpy) < 0) {
                ret = -EIO;
                goto cleanup;
            }
            sleep_ms(15);
            if (state == 0) break;
        }
    }
    sleep_ms(20);

cleanup:
    if (vp) {
        wl_proxy_marshal_flags(vp, 8, NULL, 1, WL_MARSHAL_FLAG_DESTROY);
        wl_display_roundtrip(dpy);
    }
    if (st.vk_mgr) wl_proxy_destroy(st.vk_mgr);
    if (st.vp_mgr) wl_proxy_destroy(st.vp_mgr);
    if (st.seat) wl_proxy_destroy(st.seat);
    wl_registry_destroy(reg);
    wl_display_disconnect(dpy);
    return ret;
}

int oma_vp_scroll(int vertical_steps, int horizontal_steps) {
    if (vertical_steps == 0 && horizontal_steps == 0) return -EINVAL;
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return -ECONNREFUSED;

    struct wl_state st = {0};
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &reg_listener, &st);
    int rc = wl_display_roundtrip(dpy);
    int ret = 0;
    struct wl_proxy *vp = NULL;

    if (rc < 0 || !st.vp_mgr) {
        ret = -ENODEV;
        goto cleanup;
    }
    vp = wl_proxy_marshal_flags(st.vp_mgr, 0, &zwlr_virtual_pointer_v1_interface,
                                1, 0, NULL, NULL);
    if (!vp) {
        ret = -EIO;
        goto cleanup;
    }

    wl_proxy_marshal_flags(vp, 5, NULL, 1, 0, (uint32_t)0); /* WL_POINTER_AXIS_SOURCE_WHEEL */
    if (vertical_steps != 0) {
        wl_fixed_t val = wl_fixed_from_int(vertical_steps * 15);
        wl_proxy_marshal_flags(vp, 7, NULL, 1, 0, now_ms(), (uint32_t)0, val, (int32_t)vertical_steps);
    }
    if (horizontal_steps != 0) {
        wl_fixed_t val = wl_fixed_from_int(horizontal_steps * 15);
        wl_proxy_marshal_flags(vp, 7, NULL, 1, 0, now_ms(), (uint32_t)1, val, (int32_t)horizontal_steps);
    }
    wl_proxy_marshal_flags(vp, 4, NULL, 1, 0);
    if (wl_display_roundtrip(dpy) < 0) ret = -EIO;

cleanup:
    if (vp) {
        wl_proxy_marshal_flags(vp, 8, NULL, 1, WL_MARSHAL_FLAG_DESTROY);
        wl_display_roundtrip(dpy);
    }
    if (st.vk_mgr) wl_proxy_destroy(st.vk_mgr);
    if (st.vp_mgr) wl_proxy_destroy(st.vp_mgr);
    if (st.seat) wl_proxy_destroy(st.seat);
    wl_registry_destroy(reg);
    wl_display_disconnect(dpy);
    return ret;
}
