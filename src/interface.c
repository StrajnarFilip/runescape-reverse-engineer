/* Action-bar slot and binding tables. No game calls or memory writes. */
#include "interface.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "clock.h"
#include "decode_utils.h"
#include "inventory.h"
#include "memory.h"
#include "variables.h"

_Static_assert(sizeof(rs3_interface_info) == 32, "ABI interface info layout");
_Static_assert(sizeof(rs3_interface_observation) == 16, "ABI interface observation layout");
_Static_assert(sizeof(rs3_action_bar_slot) == 232, "ABI action bar layout");
_Static_assert(offsetof(rs3_action_bar_slot, raw_packed) == 72, "ABI action bar alignment");
_Static_assert(sizeof(rs3_pointer_candidate) == 304, "ABI pointer candidate layout");
_Static_assert(sizeof(rs3_minimap_candidate) == 64, "ABI minimap candidate layout");
_Static_assert(sizeof(rs3_action_label) == 224, "ABI action label layout");

#define MINIMAP_INTERFACE            1465u
#define MINIMAP_COMPONENT            0u
#define MINIMAP_COMPONENT_VTABLE_RVA 0x1531208u
#define MINIMAP_HANDLER_SLOT_OFFSET  0x30u
#define MINIMAP_HANDLER_RVA          0x320c00u
#define MINIMAP_MANAGER_OFFSET       0x19898u
#define MINIMAP_COMPONENT_BYTES      0x230u
#define MINIMAP_RECT_OFFSET          0x78u
#define MINIMAP_OWNER_OFFSET         0x220u
#define MINIMAP_SPRITE_OFFSET        0x228u
#define MINIMAP_SPRITE_VTABLE_RVA    0x15de040u
#define MINIMAP_SPRITE_SCALE_OFFSET  0x548u
#define MINIMAP_SPRITE_SHAPE_OFFSET  0x578u
#define MINIMAP_MODE_OFFSET          0x10u
#define MINIMAP_ZOOM_OFFSET          0x3cu
#define MINIMAP_MAX_DIMENSION        32768
#define UI_COMPONENT_VECTOR_OFFSET   8u
#define UI_COMPONENT_ENTRY_BYTES     24u
#define UI_COMPONENT_POINTER_OFFSET  16u

#define STORED_BAR_COUNT            18u
#define DISPLAY_PRESETS_VAR         10160u
#define PACKED_TYPE_SHIFT           17u
#define PACKED_TYPE_MASK            127u
#define PACKED_ID_SHIFT             4u
#define PACKED_ID_MASK              8191u
#define MAX_INTERFACE_VARIABLES     192u
#define MAIN_EXTRA_SLOT_FIRST_VAR   4415u
#define MAIN_EXTRA_OBJECT_FIRST_VAR 4429u
#define FIRST_EXTENDED_SLOT         12u
#define GAME_MODIFIER_CONTROL       2u
#define FIRST_FUNCTION_KEY          1u
#define LAST_FUNCTION_KEY           12u

/* Original 951-3 only. These are attachment records, not the loaded-interface cache. */
#define UI_MANAGER_OFFSET           0x19910u
#define UI_MANAGER_VTABLE_RVA       0x15382c8u
#define UI_LOOKUP_VTABLE_OFFSET     0x10u
#define UI_LOOKUP_VTABLE_RVA        0x15382e8u
#define UI_CACHE_HEADER_OFFSET      0x50u
#define UI_ROOT_OFFSET              0xf8u
#define UI_ATTACHMENT_HEADER_OFFSET 0x118u
#define UI_ATTACHMENT_NODE_BYTES    32u
#define UI_ATTACHMENT_VALUE_BYTES   16u
#define UI_ATTACHMENT_VALUE_OFFSET  16u
#define UI_ATTACHMENT_NEXT_OFFSET   24u
#define UI_CHILD_ID_OFFSET          12u
#define UI_MAX_BUCKETS              1024u
#define UI_MAX_ATTACHMENTS          512u
#define UI_MAX_CACHED_INTERFACES    8192u
#define UI_DESKTOP_ROOT             1477u
#define UI_BANK_INTERFACE           517u
#define UI_BANK_PARENT_COMPONENT    706u
#define UI_ENRAGE_INTERFACE         720u
#define UI_ENRAGE_PARENT_COMPONENT  748u
#define UI_ENRAGE_HEADING_COMPONENT 3u
#define UI_TEXT_VTABLE_RVA          0x1530678u
#define UI_TEXT_OFFSET              0x190u
#define UI_COMPONENT_ID_OFFSET      0x18u
#define UI_HEADING_MAX_BYTES        64u
#define UI_MAX_COMPONENTS           4096u

/* Static 951-3 menu paths; the record's semantic meaning is not live calibrated. */
#define POINTER_MANAGER_OFFSET     0x19938u
#define POINTER_OWNER_OFFSET       8u
#define POINTER_LEGACY_MENU_OFFSET 0x68u
#define POINTER_MENU_MODE_OFFSET   0x1428u
#define POINTER_MODERN_MENU_OFFSET 0x17b0u
#define POINTER_RECORD_OFFSET      0x1400u
#define POINTER_RECORD_BYTES       0x60u
#define POINTER_VERB_OFFSET        0x18u
#define POINTER_TYPE_OFFSET        0x38u
#define POINTER_ITEM_OFFSET        0x44u
#define POINTER_REFERENCE_OFFSET   0x48u
#define POINTER_ARG1_OFFSET        0x4cu
#define POINTER_ARG2_OFFSET        0x50u
#define POINTER_TEXT_HEADER_BYTES  24u
#define POINTER_TEXT_TAG_OFFSET    23u
#define POINTER_TEXT_HEAP_FLAG     0x80u
#define POINTER_TEXT_CAPACITY      RS3_POINTER_TEXT_CAPACITY
#define POINTER_MANAGER_GUARD_RVA  0x320c2fu
#define POINTER_RECORD_GUARD_RVA   0x391305u

static const char enrage_heading[] = "Choose initial enrage.";

typedef struct ui_code_guard
{
    uint32_t rva;
    uint32_t size;
    unsigned char bytes[32];
} ui_code_guard;

/* GetInterface thunk/body, attachment bucket lookup and child-ID load. */
static const ui_code_guard ui_guards[] = {
    {0x3c7f90, 9, {0x48, 0x83, 0xc1, 0x28, 0xe9, 0xc7, 0x90, 0x8a, 0x00}},
    {0xc71060, 32, {0x48, 0x83, 0xec, 0x28, 0x4c, 0x8b, 0x41, 0x18, 0x48, 0x8b, 0x41,
                    0x20, 0x49, 0x2b, 0xc0, 0x48, 0xc1, 0xf8, 0x04, 0x3b, 0xd0, 0x7d,
                    0x11, 0x48, 0x63, 0xc2, 0x48, 0xc1, 0xe0, 0x04, 0x49, 0x03}},
    {0x3ca949,
     14,
     {0x41, 0x8b, 0x8e, 0x10, 0x01, 0x00, 0x00, 0x4d, 0x8b, 0x8e, 0x08, 0x01, 0x00, 0x00}},
    {0x3ca9a7, 3, {0x8b, 0x50, 0x0c}}};

typedef struct ui_attachment_read
{
    uint64_t address;
    uint64_t value_address;
    unsigned char node[UI_ATTACHMENT_NODE_BYTES];
    unsigned char value[UI_ATTACHMENT_VALUE_BYTES];
} ui_attachment_read;

/** Check loaded instructions as well as the executable profile checked at attachment. */
static int ui_code_matches(rs3_context *context)
{
    for (unsigned index = 0; index < sizeof ui_guards / sizeof *ui_guards; index++)
    {
        const ui_code_guard *guard = &ui_guards[index];
        if (!profile_code_matches(context, guard->rva, guard->bytes, guard->size))
        {
            return 0;
        }
    }
    return 1;
}

/** Validate an interface cache record without mistaking cached presence for open state. */
static int ui_cache_has_id(rs3_context *context, const unsigned char *cache_header, uint32_t id)
{
    uint64_t begin = decode_u64(cache_header);
    uint64_t end = decode_u64(cache_header + 8);
    if (!is_valid_remote_pointer(begin) || end < begin || (end - begin) % 16 != 0 ||
        (end - begin) / 16 > UI_MAX_CACHED_INTERFACES || id >= (end - begin) / 16)
    {
        return 0;
    }
    unsigned char pair[16];
    unsigned char pair_after[16];
    uint32_t observed_id;
    return memory_read(context, begin + id * 16ull, pair, sizeof pair) &&
           is_valid_remote_pointer(decode_u64(pair + 8)) &&
           memory_read(context, decode_u64(pair + 8), &observed_id, sizeof observed_id) &&
           observed_id == id &&
           memory_read(context, begin + id * 16ull, pair_after, sizeof pair_after) &&
           memcmp(pair, pair_after, sizeof pair) == 0;
}

/**
 * Read the labelled heading of generic interface 720. Return 1 for the exact
 * enrage heading, 0 for another heading, -1 for an unreadable/torn record.
 * No game string or component getter is called.
 */
static int enrage_heading_matches(rs3_context *context, const unsigned char *cache_header)
{
    uint64_t cache = decode_u64(cache_header);
    unsigned char pair[16];
    unsigned char vector[16];
    unsigned char entry[24];
    unsigned char component[32];
    unsigned char text_header[24];
    if (!memory_read(context, cache + UI_ENRAGE_INTERFACE * 16ull, pair, sizeof pair))
    {
        return -1;
    }
    uint64_t interface_record = decode_u64(pair + 8);
    if (!memory_read(context, interface_record + 8, vector, sizeof vector))
    {
        return -1;
    }
    uint64_t begin = decode_u64(vector);
    uint64_t end = decode_u64(vector + 8);
    if (!is_valid_remote_pointer(begin) || end < begin || (end - begin) % 24 != 0 ||
        (end - begin) / 24 > UI_MAX_COMPONENTS ||
        UI_ENRAGE_HEADING_COMPONENT >= (end - begin) / 24 ||
        !memory_read(context, begin + UI_ENRAGE_HEADING_COMPONENT * 24ull, entry, sizeof entry))
    {
        return -1;
    }
    uint64_t object = decode_u64(entry + 16);
    if (!memory_read(context, object, component, sizeof component) ||
        decode_u64(component) !=
            context->target.module_base +
                profile_resolve_rva(context->target.profile, UI_TEXT_VTABLE_RVA) ||
        decode_u32(component + UI_COMPONENT_ID_OFFSET) !=
            (UI_ENRAGE_HEADING_COMPONENT << 16 | UI_ENRAGE_INTERFACE) ||
        !memory_read(context, object + UI_TEXT_OFFSET, text_header, sizeof text_header))
    {
        return -1;
    }
    char text[UI_HEADING_MAX_BYTES + 1];
    uint64_t length;
    int heap = (text_header[23] & 128) != 0;
    if (heap)
    {
        length = decode_u64(text_header + 8);
        if (length > UI_HEADING_MAX_BYTES ||
            !memory_read(context, decode_u64(text_header), text, (size_t)length))
        {
            return -1;
        }
    }
    else
    {
        if (text_header[23] > 23)
        {
            return -1;
        }
        length = 23 - text_header[23];
        memcpy(text, text_header, (size_t)length);
    }
    unsigned char after[32];
    unsigned char text_after[UI_HEADING_MAX_BYTES + 1];
    if (!memory_read(context, object + UI_TEXT_OFFSET, after, sizeof text_header) ||
        memcmp(after, text_header, sizeof text_header) != 0 ||
        (heap && (!memory_read(context, decode_u64(text_header), text_after, (size_t)length) ||
                  memcmp(text_after, text, (size_t)length) != 0)) ||
        !memory_read(context, object, after, sizeof component) ||
        memcmp(after, component, sizeof component) != 0 ||
        !memory_read(context, begin + UI_ENRAGE_HEADING_COMPONENT * 24ull, after, sizeof entry) ||
        memcmp(after, entry, sizeof entry) != 0 ||
        !memory_read(context, interface_record + 8, after, sizeof vector) ||
        memcmp(after, vector, sizeof vector) != 0 ||
        !memory_read(context, cache + UI_ENRAGE_INTERFACE * 16ull, after, sizeof pair) ||
        memcmp(after, pair, sizeof pair) != 0 || !is_valid_utf8(text, (uint32_t)length))
    {
        return -1;
    }
    return entry[0] == 0 && length == sizeof enrage_heading - 1 &&
           memcmp(text, enrage_heading, (size_t)length) == 0;
}

/**
 * Read every attachment, then re-read all nodes, payloads, buckets and identities.
 * Bank root and the initial-enrage chooser were labelled live. Attachment
 * does not prove a subpanel/button is visible, unobstructed or clickable.
 */
static void stage_ui_roots(rs3_context *context, rs3_snapshot *snapshot, uint64_t client_address)
{
    rs3_interface_observation *bank = &snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    rs3_interface_observation *enrage = &snapshot->interfaces[RS3_UI_ENRAGE - 1];
    bank->reason = RS3_UI_READ_FAILED;
    enrage->reason = RS3_UI_READ_FAILED;
    if (!ui_code_matches(context))
    {
        bank->reason = RS3_UI_UNSUPPORTED_PROFILE;
        enrage->reason = RS3_UI_UNSUPPORTED_PROFILE;
        return;
    }
    uint64_t world;
    uint64_t manager;
    uint64_t vtable;
    uint64_t lookup_vtable;
    uint32_t scene_state;
    uint32_t root;
    if (!memory_read_pointer(context, client_address + LAYOUT_STATE_POINTER_OFFSET, &world) ||
        !memory_read(context, world + LAYOUT_GAME_STATE_OFFSET, &scene_state, sizeof scene_state) ||
        scene_state != LAYOUT_IN_GAME_STATE ||
        !memory_read_pointer(context, world + UI_MANAGER_OFFSET, &manager) || manager == 0 ||
        !memory_read_pointer(context, manager, &vtable) ||
        vtable != context->target.module_base +
                      profile_resolve_rva(context->target.profile, UI_MANAGER_VTABLE_RVA) ||
        !memory_read_pointer(context, manager + UI_LOOKUP_VTABLE_OFFSET, &lookup_vtable) ||
        lookup_vtable != context->target.module_base +
                             profile_resolve_rva(context->target.profile, UI_LOOKUP_VTABLE_RVA) ||
        !memory_read(context, manager + UI_ROOT_OFFSET, &root, sizeof root))
    {
        return;
    }
    if (root != UI_DESKTOP_ROOT)
    {
        bank->reason = RS3_UI_UNMAPPED;
        enrage->reason = RS3_UI_UNMAPPED;
        return;
    }
    unsigned char cache_header[16];
    unsigned char header[24];
    if (!memory_read(context, manager + UI_CACHE_HEADER_OFFSET, cache_header,
                     sizeof cache_header) ||
        !ui_cache_has_id(context, cache_header, root) ||
        !memory_read(context, manager + UI_ATTACHMENT_HEADER_OFFSET, header, sizeof header))
    {
        return;
    }
    uint64_t bucket_address = decode_u64(header);
    uint64_t bucket_count = decode_u64(header + 8);
    uint64_t expected_count = decode_u64(header + 16);
    if (!is_valid_remote_pointer(bucket_address) || bucket_count == 0 ||
        bucket_count > UI_MAX_BUCKETS || expected_count > UI_MAX_ATTACHMENTS)
    {
        return;
    }
    uint64_t buckets[UI_MAX_BUCKETS + 1];
    uint64_t buckets_after[UI_MAX_BUCKETS + 1];
    size_t bucket_bytes = (size_t)(bucket_count + 1) * sizeof(uint64_t);
    if (!memory_read(context, bucket_address, buckets, bucket_bytes))
    {
        return;
    }
    uint64_t sentinel = buckets[bucket_count];
    ui_attachment_read reads[UI_MAX_ATTACHMENTS];
    unsigned read_count = 0;
    int bank_attached = 0;
    int other_bank_parent = 0;
    int enrage_attached = 0;
    int other_enrage_parent = 0;
    for (uint64_t bucket_index = 0; bucket_index < bucket_count; bucket_index++)
    {
        uint64_t node = buckets[bucket_index];
        while (node != 0 && node != sentinel)
        {
            if (read_count == UI_MAX_ATTACHMENTS)
            {
                return;
            }
            for (unsigned index = 0; index < read_count; index++)
            {
                if (reads[index].address == node)
                {
                    return;
                }
            }
            ui_attachment_read *read = &reads[read_count++];
            read->address = node;
            if (!memory_read(context, node, read->node, sizeof read->node))
            {
                return;
            }
            uint32_t key = decode_u32(read->node);
            for (unsigned index = 0; index + 1 < read_count; index++)
            {
                if (decode_u32(reads[index].node) == key)
                {
                    return;
                }
            }
            read->value_address = decode_u64(read->node + UI_ATTACHMENT_VALUE_OFFSET);
            if (key % bucket_count != bucket_index ||
                !memory_read(context, read->value_address, read->value, sizeof read->value))
            {
                return;
            }
            int32_t child = decode_i32(read->value + UI_CHILD_ID_OFFSET);
            if (child < 0 || child >= (int32_t)UI_MAX_CACHED_INTERFACES)
            {
                return;
            }
            if (child == (int32_t)UI_BANK_INTERFACE)
            {
                if (key == (UI_DESKTOP_ROOT << 16 | UI_BANK_PARENT_COMPONENT))
                {
                    bank_attached = 1;
                }
                else
                {
                    other_bank_parent = 1;
                }
            }
            if (child == (int32_t)UI_ENRAGE_INTERFACE)
            {
                if (key == (UI_DESKTOP_ROOT << 16 | UI_ENRAGE_PARENT_COMPONENT))
                {
                    enrage_attached = 1;
                }
                else
                {
                    other_enrage_parent = 1;
                }
            }
            node = decode_u64(read->node + UI_ATTACHMENT_NEXT_OFFSET);
        }
    }
    if (read_count != expected_count ||
        (bank_attached && !ui_cache_has_id(context, cache_header, UI_BANK_INTERFACE)) ||
        (enrage_attached && !ui_cache_has_id(context, cache_header, UI_ENRAGE_INTERFACE)))
    {
        return;
    }
    unsigned char bytes[UI_ATTACHMENT_NODE_BYTES];
    for (unsigned index = 0; index < read_count; index++)
    {
        const ui_attachment_read *read = &reads[index];
        if (!memory_read(context, read->address, bytes, sizeof read->node) ||
            memcmp(bytes, read->node, sizeof read->node) != 0 ||
            !memory_read(context, read->value_address, bytes, sizeof read->value) ||
            memcmp(bytes, read->value, sizeof read->value) != 0)
        {
            return;
        }
    }
    int heading = enrage_attached ? enrage_heading_matches(context, cache_header) : 1;
    if (!memory_read(context, bucket_address, buckets_after, bucket_bytes) ||
        memcmp(buckets, buckets_after, bucket_bytes) != 0 ||
        !memory_read(context, manager + UI_ATTACHMENT_HEADER_OFFSET, bytes, sizeof header) ||
        memcmp(bytes, header, sizeof header) != 0 ||
        !memory_read(context, manager + UI_CACHE_HEADER_OFFSET, bytes, sizeof cache_header) ||
        memcmp(bytes, cache_header, sizeof cache_header) != 0)
    {
        return;
    }
    uint64_t world_after;
    uint64_t manager_after;
    uint32_t scene_after;
    uint32_t root_after;
    uint64_t vtable_after;
    uint64_t lookup_after;
    if (!memory_read_pointer(context, client_address + LAYOUT_STATE_POINTER_OFFSET, &world_after) ||
        world_after != world ||
        !memory_read_pointer(context, world + UI_MANAGER_OFFSET, &manager_after) ||
        manager_after != manager ||
        !memory_read(context, world + LAYOUT_GAME_STATE_OFFSET, &scene_after, sizeof scene_after) ||
        scene_after != scene_state ||
        !memory_read(context, manager + UI_ROOT_OFFSET, &root_after, sizeof root_after) ||
        root_after != root || !memory_read_pointer(context, manager, &vtable_after) ||
        vtable_after != vtable ||
        !memory_read_pointer(context, manager + UI_LOOKUP_VTABLE_OFFSET, &lookup_after) ||
        lookup_after != lookup_vtable)
    {
        return;
    }
    if (other_bank_parent)
    {
        bank->reason = RS3_UI_UNMAPPED;
    }
    else
    {
        bank->interface_id = UI_BANK_INTERFACE;
        bank->open = bank_attached;
        bank->reason = RS3_UI_CONFIRMED;
    }
    if (other_enrage_parent || heading == 0)
    {
        enrage->reason = RS3_UI_UNMAPPED;
    }
    else if (heading > 0)
    {
        enrage->interface_id = UI_ENRAGE_INTERFACE;
        enrage->open = enrage_attached;
        enrage->reason = RS3_UI_CONFIRMED;
    }
}

/* Bases are from the compact gamevals names, checked against local VarBit definitions. */
static const uint32_t packed_bases[STORED_BAR_COUNT] = {739,  751,   763,   775,   787,   5265,
                                                        5279, 5293,  5307,  5321,  8759,  8773,
                                                        8787, 10100, 10114, 11219, 11233, 11247};
static const uint32_t object_bases[STORED_BAR_COUNT] = {823,  835,   847,   859,   871,   5335,
                                                        5349, 5363,  5377,  5391,  8801,  8815,
                                                        8829, 10128, 10142, 11261, 11275, 11289};

/*
 * Groups 5..8 and modifier groups 2..3 hold other main-bar controls. They do
 * not belong to Additional Bar 1. Ignoring this gap misassigns every prayer.
 * 2026-11-11: displayed preset 6, slots 1..4, matched all four user chords.
 */
static const uint32_t key_groups[RS3_DISPLAYED_ACTION_BARS][4] = {{2852, 2853, 2854, 2855},
                                                                  {4997, 4998, 4999, 5000},
                                                                  {5001, 5002, 5003, 5004},
                                                                  {5005, 5006, 5007, 5008},
                                                                  {5009, 5010, 6302, 6620}};
static const uint32_t modifier_groups[RS3_DISPLAYED_ACTION_BARS] = {2859, 5011, 5012, 5013, 6303};

typedef struct interface_variable
{
    uint32_t id;
    int64_t value;
    int present;
    int readable;
} interface_variable;

typedef struct interface_variables
{
    variable_table table;
    interface_variable entries[MAX_INTERFACE_VARIABLES];
    unsigned count;
    int available;
} interface_variables;

typedef struct slot_definition
{
    uint32_t type;
    uint32_t id;
    uint32_t struct_id;
} slot_definition;

/* Compact ability bindings, not an extracted cache catalog. Filled below. */
static const slot_definition ability_definitions[] = {
    {1, 29, 1488},   /* Bladed Dive */
    {4, 14, 1491},   /* Salt the Wound */
    {4, 1, 14663},   /* Piercing Shot */
    {4, 2, 14664},   /* Binding Shot */
    {4, 4, 14666},   /* Snipe */
    {4, 20, 14667},  /* Fragmentation Shot */
    {4, 5, 14668},   /* Ricochet */
    {4, 6, 14669},   /* Snap Shot */
    {4, 7, 14670},   /* Rapid Fire */
    {4, 8, 14671},   /* Bombardment */
    {4, 21, 14672},  /* Incendiary Shot */
    {4, 22, 14673},  /* Unload */
    {4, 9, 14674},   /* Deadshot */
    {1, 16, 14677},  /* Slice */
    {1, 1, 14678},   /* Barge */
    {1, 2, 14679},   /* Adaptive Strike */
    {1, 18, 14681},  /* Smash */
    {1, 3, 14682},   /* Backhand */
    {1, 19, 14683},  /* Slaughter */
    {1, 4, 14684},   /* Flurry */
    {1, 12, 14685},  /* Hurricane */
    {1, 5, 14686},   /* Overpower */
    {1, 21, 14687},  /* Massacre */
    {1, 6, 14688},   /* Meteor Strike */
    {1, 9, 14700},   /* Punish */
    {1, 10, 14701},  /* Fury */
    {1, 25, 14702},  /* Decimate */
    {1, 27, 14703},  /* Cleave */
    {1, 11, 14704},  /* Assault */
    {1, 28, 14705},  /* Quake */
    {1, 20, 14706},  /* Destroy */
    {1, 13, 14707},  /* Berserk */
    {1, 28, 14708},  /* Frenzy */
    {1, 14, 14709},  /* Pulverise */
    {5, 1, 14710},   /* Anticipation */
    {5, 2, 14711},   /* Freedom */
    {5, 3, 14712},   /* Provoke */
    {5, 4, 14713},   /* Resonance */
    {5, 5, 14714},   /* Preparation */
    {5, 6, 14715},   /* Bash */
    {5, 7, 14716},   /* Reflect */
    {5, 8, 14717},   /* Debilitate */
    {5, 9, 14718},   /* Revenge */
    {5, 10, 14719},  /* Barricade */
    {5, 11, 14720},  /* Rejuvenate */
    {5, 12, 14721},  /* Immortality */
    {3, 1, 14725},   /* Runic Charge */
    {3, 3, 14727},   /* Impact */
    {3, 4, 14728},   /* Chain */
    {3, 5, 14729},   /* Combust */
    {3, 6, 14730},   /* Dragon Breath */
    {3, 7, 14731},   /* Asphyxiate */
    {3, 8, 14732},   /* Detonate */
    {3, 9, 14733},   /* Wild Magic */
    {3, 10, 14734},  /* Metamorphosis */
    {3, 10, 14735},  /* Tsunami */
    {3, 11, 14736},  /* Omnipower */
    {4, 10, 19251},  /* Death's Swiftness */
    {5, 13, 19252},  /* Natural Instinct */
    {3, 164, 19254}, /* Sunshine */
    {1, 22, 19255},  /* Balanced Strike */
    {4, 23, 19340},  /* Dazing Shot */
    {3, 165, 19342}, /* Sonic Wave */
    {3, 166, 19343}, /* Concentrated Blast */
    {5, 14, 25028},  /* Devotion */
    {4, 12, 28177},  /* Shadow Tendrils */
    {1, 23, 28178},  /* Blood Tendrils */
    {3, 169, 28180}, /* Smoke Tendrils */
    {3, 171, 28431}, /* Deep Impact */
    {3, 217, 28927}, /* Magma Tempest */
    {3, 172, 31985}, /* Corruption Blast */
    {4, 13, 31986},  /* Corruption Shot */
    {5, 15, 37206},  /* Unsullied */
    {5, 16, 37207},  /* Aggression */
    {3, 204, 37220}, /* Golden Touch */
    {3, 192, 39530}, /* Shock */
    {3, 193, 39531}, /* Horror */
    {4, 15, 39532},  /* Demoralise */
    {4, 16, 39533},  /* Rout */
    {1, 8, 44244},   /* Dismember */
    {5, 17, 45045},  /* Divert */
    {5, 18, 45340},  /* Cease */
    {3, 216, 45800}, /* Magma Tempest (Targeted) */
    {4, 17, 45801},  /* Quiver ammo slot 1 */
    {4, 18, 45802},  /* Quiver ammo slot 2 */
    {1, 15, 46279},  /* Chaos Roar */
    {1, 100, 49531}, /* Basic<nbsp>Attack */
    {3, 258, 52777}, /* Basic<nbsp>Attack */
    {1, 16, 52781},  /* Rend */
    {1, 8, 52788},   /* Slaughter */
    {1, 8, 52789},   /* Massacre */
    {4, 100, 52795}, /* Basic<nbsp>Attack */
    {4, 19, 52796},  /* Imbue: Shadows */
    {4, 11, 52799},  /* Galeshot */
    {3, 265, 53444}, /* Sanguine offering */
};

uint32_t rs3_interface_sizeof(uint32_t structure)
{
    switch (structure)
    {
        case 1:
            return sizeof(rs3_interface_info);
        case 2:
            return sizeof(rs3_interface_observation);
        case 3:
            return sizeof(rs3_action_bar_slot);
        case 4:
            return sizeof(rs3_pointer_candidate);
        case 5:
            return sizeof(rs3_minimap_candidate);
        case 6:
            return sizeof(rs3_action_label);
        default:
            return 0;
    }
}

#define LABEL_COMPONENT_BYTES     0x1c0u
#define LABEL_TEXT_OFFSET         0x190u
#define LABEL_GRAPHIC_VTABLE_RVA  0x1530520u
#define LABEL_NAME_POINTER_OFFSET 0x98u
#define LABEL_ICON_OFFSET         0x188u
#define LABEL_ITEM_OFFSET         0x1b8u

/** Read one bounded ASCII SSO member and verify both its header and heap text. */
static int label_text(rs3_context *context, uint64_t component, const unsigned char *data,
                      char *out, size_t capacity)
{
    const unsigned char *header = data + LABEL_TEXT_OFFSET;
    int heap = (header[23] & 128) != 0;
    uint64_t length = heap ? decode_u64(header + 8) : 23u - header[23];
    if (length == 0 || length >= capacity || (!heap && header[23] > 23))
    {
        return 0;
    }
    if (heap)
    {
        if (!memory_read(context, decode_u64(header), out, (size_t)length))
        {
            return 0;
        }
    }
    else
    {
        memcpy(out, header, (size_t)length);
    }
    for (uint64_t index = 0; index < length; index++)
    {
        if ((unsigned char)out[index] < 32 || (unsigned char)out[index] > 126)
        {
            return 0;
        }
    }
    unsigned char after[32];
    if (!memory_read(context, component + LABEL_TEXT_OFFSET, after, 24) ||
        memcmp(header, after, 24) != 0 ||
        (heap && (!memory_read(context, decode_u64(header), after, (size_t)length) ||
                  memcmp(out, after, (size_t)length) != 0)))
    {
        return 0;
    }
    out[length] = '\0';
    return 1;
}

/** Translate the small key-label vocabulary needed by the observed native bars. */
static int label_chord(const char *label, uint32_t *key, uint32_t *modifiers)
{
    *modifiers = 0;
    if (label[0] && label[1] == '-')
    {
        *modifiers = label[0] == 'c'   ? RS3_KEY_CTRL
                     : label[0] == 's' ? RS3_KEY_SHIFT
                     : label[0] == 'a' ? RS3_KEY_ALT
                                       : 0;
        if (*modifiers == 0)
        {
            return 0;
        }
        label += 2;
    }
    size_t length = strlen(label);
    if (length == 1 &&
        ((label[0] >= 'A' && label[0] <= 'Z') || (label[0] >= '0' && label[0] <= '9')))
    {
        *key = (unsigned char)label[0];
        return 1;
    }
    if (length >= 2 && length <= 3 && label[0] == 'F' && label[1] >= '1' && label[1] <= '9')
    {
        uint32_t number = (uint32_t)(label[1] - '0');
        if (length == 3)
        {
            if (label[2] < '0' || label[2] > '9')
            {
                return 0;
            }
            number = number * 10 + (uint32_t)(label[2] - '0');
        }
        if (number <= 12)
        {
            *key = VK_F1 + number - 1;
            return 1;
        }
    }
    if (!strcmp(label, "PgUp") || !strcmp(label, "PgDn") || !strcmp(label, "="))
    {
        *key = !strcmp(label, "PgUp") ? VK_PRIOR : !strcmp(label, "PgDn") ? VK_NEXT : VK_OEM_PLUS;
        return 1;
    }
    if (!strcmp(label, "Ins") || !strcmp(label, "Hm") || !strcmp(label, "Del"))
    {
        *key = !strcmp(label, "Ins") ? VK_INSERT : !strcmp(label, "Hm") ? VK_HOME : VK_DELETE;
        return 1;
    }
    return 0;
}

/** Read a static definition-indexed component; the pointer at entry+16 is the component. */
static int label_component(rs3_context *context, uint64_t begin, uint64_t end, uint32_t group,
                           uint32_t component_id, uint64_t expected_vtable, uint64_t *address,
                           unsigned char *data)
{
    unsigned char entry[24], after[24];
    if (!is_valid_remote_pointer(begin) || end < begin || (end - begin) % 24 != 0 ||
        (end - begin) / 24 > UI_MAX_COMPONENTS || component_id >= (end - begin) / 24 ||
        !memory_read(context, begin + component_id * 24ull, entry, sizeof entry))
    {
        return 0;
    }
    *address = decode_u64(entry + 16);
    return memory_read(context, *address, data, LABEL_COMPONENT_BYTES) &&
           decode_u64(data) == expected_vtable &&
           decode_u32(data + UI_COMPONENT_ID_OFFSET) == (component_id << 16 | group) &&
           memory_read(context, begin + component_id * 24ull, after, sizeof after) &&
           memcmp(entry, after, sizeof entry) == 0;
}

/** All memory and snapshot state is protected by the caller's lifecycle lock. */
static int read_action_label_locked(rs3_context *context, uint64_t sequence, uint32_t display_bar,
                                    uint32_t slot, rs3_action_label *out)
{
    static const uint32_t groups[5] = {1430, 1670, 1671, 1672, 1673};
    static const uint32_t first_label[5] = {73, 28, 26, 23, 23};
    static const uint32_t preset_label[5] = {265, 13, 13, 10, 10};
    const rs3_snapshot *frame = context->latest_frame;
    const rs3_action_bar_slot *bar_slot = &frame->action_bar[(display_bar - 1) * 14 + slot - 1];
    if (!profile_uses_primary_layout(context->target.profile) || !ui_code_matches(context) ||
        context->sample_sequence != sequence || frame->info.sequence != sequence ||
        frame->info.pid != context->target.pid ||
        frame->info.process_creation_time != context->target.process_creation_time ||
        !(bar_slot->flags & RS3_BAR_PRESET_KNOWN) || bar_slot->display_bar != display_bar ||
        bar_slot->slot != slot)
    {
        return 0;
    }
    uint64_t client, world, manager, vtable;
    uint32_t state;
    unsigned char cache[16], pair[16], vector[16], component[LABEL_COMPONENT_BYTES];
    uint32_t group = groups[display_bar - 1];
    if (!domain_capture(context, DOMAIN_CLIENT, &client) ||
        !memory_read_pointer(context, client + 8, &world) ||
        !memory_read(context, world + LAYOUT_GAME_STATE_OFFSET, &state, sizeof state) ||
        state != LAYOUT_IN_GAME_STATE ||
        !memory_read_pointer(context, world + UI_MANAGER_OFFSET, &manager) ||
        !memory_read_pointer(context, manager, &vtable) ||
        vtable != context->target.module_base +
                      profile_resolve_rva(context->target.profile, UI_MANAGER_VTABLE_RVA) ||
        !memory_read(context, manager + UI_CACHE_HEADER_OFFSET, cache, sizeof cache) ||
        !ui_cache_has_id(context, cache, group) ||
        !memory_read(context, decode_u64(cache) + group * 16ull, pair, sizeof pair) ||
        !memory_read(context, decode_u64(pair + 8) + 8, vector, sizeof vector))
    {
        return 0;
    }
    uint64_t begin = decode_u64(vector), end = decode_u64(vector + 8), address;
    char preset[8];
    if (!label_component(context, begin, end, group, preset_label[display_bar - 1],
                         context->target.module_base +
                             profile_resolve_rva(context->target.profile, UI_TEXT_VTABLE_RVA),
                         &address, component) ||
        !label_text(context, address, component, preset, sizeof preset))
    {
        return 0;
    }
    char expected[8];
    snprintf(expected, sizeof expected, "%u", bar_slot->preset_bar);
    if (strcmp(preset, expected))
    {
        return 0;
    }
    uint64_t preset_component = address;
    unsigned char preset_before[LABEL_COMPONENT_BYTES];
    memcpy(preset_before, component, sizeof component);
    uint32_t label_id = first_label[display_bar - 1] + (slot - 1) * 13;
    if (!label_component(context, begin, end, group, label_id,
                         context->target.module_base +
                             profile_resolve_rva(context->target.profile, UI_TEXT_VTABLE_RVA),
                         &address, component) ||
        !label_text(context, address, component, out->key_label, sizeof out->key_label))
    {
        return 0;
    }
    uint64_t text_component = address;
    unsigned char text_before[LABEL_COMPONENT_BYTES];
    memcpy(text_before, component, sizeof component);
    if (!label_component(context, begin, end, group, label_id - 7,
                         context->target.module_base +
                             profile_resolve_rva(context->target.profile, LABEL_GRAPHIC_VTABLE_RVA),
                         &address, component))
    {
        return 0;
    }
    uint64_t name_address = decode_u64(component + LABEL_NAME_POINTER_OFFSET);
    uint64_t icon_component = address;
    char name[128], name_after[128];
    if (!memory_read(context, name_address, name, sizeof name) ||
        memchr(name, 0, sizeof name) == NULL ||
        !memory_read(context, name_address, name_after, sizeof name_after) ||
        memcmp(name, name_after, sizeof name) != 0)
    {
        return 0;
    }
    size_t used = 0;
    int tag = 0;
    for (size_t index = 0; index < sizeof name && name[index]; index++)
    {
        if (name[index] == '<')
        {
            tag = 1;
        }
        else if (name[index] == '>')
        {
            tag = 0;
        }
        else if (!tag && used + 1 < sizeof out->name)
        {
            out->name[used++] = name[index];
        }
    }
    out->name[used] = '\0';
    unsigned char after[LABEL_COMPONENT_BYTES];
    uint64_t world_after, manager_after, client_after, current_component, current_vtable;
    uint32_t state_after;
    if (!used || !memory_read(context, address, after, sizeof after) ||
        memcmp(component, after, sizeof after) != 0 ||
        !memory_read(context, text_component, after, sizeof after) ||
        memcmp(text_before, after, sizeof after) != 0 ||
        !memory_read(context, preset_component, after, sizeof after) ||
        memcmp(preset_before, after, sizeof after) != 0 ||
        !memory_read_pointer(context, begin + preset_label[display_bar - 1] * 24ull + 16,
                             &current_component) ||
        current_component != preset_component ||
        !memory_read_pointer(context, begin + label_id * 24ull + 16, &current_component) ||
        current_component != text_component ||
        !memory_read_pointer(context, begin + (label_id - 7) * 24ull + 16, &current_component) ||
        current_component != icon_component ||
        !memory_read(context, decode_u64(pair + 8) + 8, after, sizeof vector) ||
        memcmp(vector, after, sizeof vector) != 0 ||
        !memory_read(context, decode_u64(cache) + group * 16ull, after, sizeof pair) ||
        memcmp(pair, after, sizeof pair) != 0 ||
        !memory_read(context, manager + UI_CACHE_HEADER_OFFSET, after, sizeof cache) ||
        memcmp(cache, after, sizeof cache) != 0 ||
        !domain_capture(context, DOMAIN_CLIENT, &client_after) || client_after != client ||
        !memory_read_pointer(context, client + 8, &world_after) || world_after != world ||
        !memory_read_pointer(context, world + UI_MANAGER_OFFSET, &manager_after) ||
        manager_after != manager || !memory_read_pointer(context, manager_after, &current_vtable) ||
        current_vtable != vtable ||
        !memory_read(context, world + LAYOUT_GAME_STATE_OFFSET, &state_after, sizeof state_after) ||
        state_after != state)
    {
        return 0;
    }
    out->observed_ns = clock_monotonic_ns();
    out->sample_sequence = sequence;
    out->pid = frame->info.pid;
    out->process_creation_time = frame->info.process_creation_time;
    out->display_bar = display_bar;
    out->preset_bar = bar_slot->preset_bar;
    out->slot = slot;
    out->item_id = decode_i32(component + LABEL_ITEM_OFFSET);
    out->sprite_id = decode_i32(component + LABEL_ICON_OFFSET);
    out->flags = RS3_LABEL_KEY_READ | RS3_LABEL_NAME_READ | RS3_LABEL_PRESET_MATCHED;
    if (label_chord(out->key_label, &out->virtual_key, &out->modifiers))
    {
        out->flags |= RS3_LABEL_CHORD_KNOWN;
    }
    out->reason = (out->flags & RS3_LABEL_CHORD_KNOWN) ? RS3_UI_CONFIRMED : RS3_UI_KEY_UNMAPPED;
    return 1;
}

int32_t rs3_read_action_label(rs3_context *context, uint64_t expected_sequence,
                              uint32_t display_bar, uint32_t slot, rs3_action_label *out,
                              uint32_t out_size)
{
    if (context == NULL || out == NULL || display_bar < 1 || display_bar > 5 || slot < 1 ||
        slot > 14)
    {
        return RS3_E_ARGUMENT;
    }
    if (out_size < sizeof *out)
    {
        return RS3_E_ABI;
    }
    memset(out, 0, sizeof *out);
    out->reason = RS3_UI_READ_FAILED;
    rs3_action_label staged = {0};
    AcquireSRWLockExclusive(&context->lifecycle_lock);
    int result = read_action_label_locked(context, expected_sequence, display_bar, slot, &staged);
    ReleaseSRWLockExclusive(&context->lifecycle_lock);
    if (result)
    {
        *out = staged;
    }
    return result ? RS3_OK : RS3_E_STATE;
}

void interface_minimap_clear(rs3_minimap_candidate *out)
{
    memset(out, 0, sizeof *out);
    out->status = RS3_UNAVAILABLE;
    out->reason = RS3_UI_FRAME_UNAVAILABLE;
}

/** Pin the component's handler and its owner, sprite, geometry and zoom loads. */
static int minimap_code_matches(rs3_context *context)
{
    static const ui_code_guard guards[] = {
        {0x320c04, 7, {0x48, 0x8b, 0x91, 0x28, 0x02, 0, 0}},
        {0x320c17, 7, {0x48, 0x8b, 0x89, 0x20, 0x02, 0, 0}},
        {0x320c1e, 7, {0x48, 0x8b, 0x81, 0x98, 0x98, 0x01, 0}},
        {0x320c50, 6, {0x8b, 0x8a, 0x78, 0x05, 0, 0}},
        {0x320c9d, 7, {0x41, 0x8b, 0x83, 0x80, 0, 0, 0}},
        {0x320cb2, 7, {0x41, 0x8b, 0x83, 0x84, 0, 0, 0}},
        {0x320d9e, 5, {0xf3, 0x0f, 0x10, 0x48, 0x3c}},
        {0x320f75, 8, {0xf3, 0x0f, 0x10, 0xa9, 0x48, 0x05, 0, 0}}};
    uint64_t handler;
    if (!profile_uses_primary_layout(context->target.profile) || !ui_code_matches(context) ||
        !memory_read_pointer(
            context,
            context->target.module_base +
                profile_resolve_rva(context->target.profile, MINIMAP_COMPONENT_VTABLE_RVA) +
                MINIMAP_HANDLER_SLOT_OFFSET,
            &handler) ||
        handler != context->target.module_base +
                       profile_resolve_rva(context->target.profile, MINIMAP_HANDLER_RVA))
    {
        return 0;
    }
    for (unsigned index = 0; index < sizeof guards / sizeof *guards; index++)
    {
        const ui_code_guard *guard = &guards[index];
        if (!profile_code_matches(context, guard->rva, guard->bytes, guard->size))
        {
            return 0;
        }
    }
    return 1;
}

void interface_minimap_stage(rs3_context *context, uint64_t world_state, rs3_minimap_candidate *out)
{
    interface_minimap_clear(out);
    out->reason = RS3_UI_UNSUPPORTED_PROFILE;
    if (!minimap_code_matches(context))
    {
        return;
    }
    out->reason = RS3_UI_READ_FAILED;
    uint64_t manager, minimap, vtable;
    uint32_t state;
    unsigned char cache[16], pair[16], vector[16], entry[UI_COMPONENT_ENTRY_BYTES];
    if (!memory_read(context, world_state + LAYOUT_GAME_STATE_OFFSET, &state, sizeof state) ||
        state != LAYOUT_IN_GAME_STATE ||
        !memory_read_pointer(context, world_state + UI_MANAGER_OFFSET, &manager) ||
        !memory_read_pointer(context, manager, &vtable) ||
        vtable != context->target.module_base +
                      profile_resolve_rva(context->target.profile, UI_MANAGER_VTABLE_RVA) ||
        !memory_read_pointer(context, world_state + MINIMAP_MANAGER_OFFSET, &minimap) ||
        !memory_read(context, manager + UI_CACHE_HEADER_OFFSET, cache, sizeof cache))
    {
        return;
    }
    if (!ui_cache_has_id(context, cache, MINIMAP_INTERFACE))
    {
        out->reason = RS3_UI_UNMAPPED;
        return;
    }
    uint64_t pair_address = decode_u64(cache) + MINIMAP_INTERFACE * 16ull;
    if (!memory_read(context, pair_address, pair, sizeof pair) ||
        !memory_read(context, decode_u64(pair + 8) + UI_COMPONENT_VECTOR_OFFSET, vector,
                     sizeof vector))
    {
        return;
    }
    uint64_t begin = decode_u64(vector), end = decode_u64(vector + 8);
    if (!is_valid_remote_pointer(begin) || end <= begin ||
        (end - begin) % UI_COMPONENT_ENTRY_BYTES != 0 ||
        (end - begin) / UI_COMPONENT_ENTRY_BYTES > UI_MAX_COMPONENTS ||
        !memory_read(context, begin + MINIMAP_COMPONENT * UI_COMPONENT_ENTRY_BYTES, entry,
                     sizeof entry))
    {
        return;
    }
    uint64_t component = decode_u64(entry + UI_COMPONENT_POINTER_OFFSET);
    unsigned char data[MINIMAP_COMPONENT_BYTES], after[MINIMAP_COMPONENT_BYTES];
    if (!memory_read(context, component, data, sizeof data) ||
        decode_u64(data) !=
            context->target.module_base +
                profile_resolve_rva(context->target.profile, MINIMAP_COMPONENT_VTABLE_RVA) ||
        decode_u32(data + UI_COMPONENT_ID_OFFSET) !=
            (MINIMAP_COMPONENT << 16 | MINIMAP_INTERFACE) ||
        decode_u64(data + MINIMAP_OWNER_OFFSET) != world_state)
    {
        return;
    }
    uint64_t sprite = decode_u64(data + MINIMAP_SPRITE_OFFSET);
    rs3_minimap_candidate staged = {0};
    uint64_t sprite_vtable;
    if (!memory_read_pointer(context, sprite, &sprite_vtable) ||
        sprite_vtable !=
            context->target.module_base +
                profile_resolve_rva(context->target.profile, MINIMAP_SPRITE_VTABLE_RVA) ||
        !memory_read(context, sprite + MINIMAP_SPRITE_SCALE_OFFSET, &staged.raw_sprite_scale,
                     sizeof staged.raw_sprite_scale) ||
        !memory_read(context, sprite + MINIMAP_SPRITE_SHAPE_OFFSET, &staged.raw_shape,
                     sizeof staged.raw_shape) ||
        !memory_read(context, minimap + MINIMAP_MODE_OFFSET, &staged.raw_mode,
                     sizeof staged.raw_mode) ||
        !memory_read(context, minimap + MINIMAP_ZOOM_OFFSET, &staged.raw_zoom,
                     sizeof staged.raw_zoom))
    {
        return;
    }
    staged.local_x = decode_i32(data + MINIMAP_RECT_OFFSET);
    staged.local_y = decode_i32(data + MINIMAP_RECT_OFFSET + 4);
    staged.width = decode_i32(data + MINIMAP_RECT_OFFSET + 8);
    staged.height = decode_i32(data + MINIMAP_RECT_OFFSET + 12);
    if (staged.width <= 0 || staged.width > MINIMAP_MAX_DIMENSION || staged.height <= 0 ||
        staged.height > MINIMAP_MAX_DIMENSION || !isfinite(staged.raw_sprite_scale) ||
        staged.raw_sprite_scale <= 0 || !isfinite(staged.raw_zoom) || staged.raw_zoom <= 0)
    {
        return;
    }
    float scale_after, zoom_after;
    int32_t shape_after, mode_after;
    uint32_t state_after, group_after;
    uint64_t manager_after, minimap_after, sprite_vtable_after, vtable_after;
    if (!memory_read(context, component, after, sizeof data) || memcmp(data, after, sizeof data) ||
        !memory_read(context, sprite + MINIMAP_SPRITE_SCALE_OFFSET, &scale_after,
                     sizeof scale_after) ||
        memcmp(&scale_after, &staged.raw_sprite_scale, sizeof scale_after) ||
        !memory_read(context, sprite + MINIMAP_SPRITE_SHAPE_OFFSET, &shape_after,
                     sizeof shape_after) ||
        shape_after != staged.raw_shape ||
        !memory_read_pointer(context, sprite, &sprite_vtable_after) ||
        sprite_vtable_after != sprite_vtable ||
        !memory_read(context, minimap + MINIMAP_MODE_OFFSET, &mode_after, sizeof mode_after) ||
        mode_after != staged.raw_mode ||
        !memory_read(context, minimap + MINIMAP_ZOOM_OFFSET, &zoom_after, sizeof zoom_after) ||
        memcmp(&zoom_after, &staged.raw_zoom, sizeof zoom_after) ||
        !memory_read(context, begin, after, sizeof entry) || memcmp(entry, after, sizeof entry) ||
        !memory_read(context, decode_u64(pair + 8) + UI_COMPONENT_VECTOR_OFFSET, after,
                     sizeof vector) ||
        memcmp(vector, after, sizeof vector) ||
        !memory_read(context, decode_u64(pair + 8), &group_after, sizeof group_after) ||
        group_after != MINIMAP_INTERFACE ||
        !memory_read(context, pair_address, after, sizeof pair) ||
        memcmp(pair, after, sizeof pair) ||
        !memory_read(context, manager + UI_CACHE_HEADER_OFFSET, after, sizeof cache) ||
        memcmp(cache, after, sizeof cache) ||
        !memory_read_pointer(context, world_state + UI_MANAGER_OFFSET, &manager_after) ||
        manager_after != manager ||
        !memory_read_pointer(context, world_state + MINIMAP_MANAGER_OFFSET, &minimap_after) ||
        minimap_after != minimap || !memory_read_pointer(context, manager, &vtable_after) ||
        vtable_after != vtable ||
        !memory_read(context, world_state + LAYOUT_GAME_STATE_OFFSET, &state_after,
                     sizeof state_after) ||
        state_after != state)
    {
        return;
    }
    staged.observed_ns = clock_monotonic_ns();
    staged.status = RS3_PARTIAL;
    staged.reason = RS3_UI_UNVALIDATED_SOURCE;
    staged.flags = RS3_MINIMAP_RAW_COMPONENT | RS3_MINIMAP_RAW_SCALE | RS3_MINIMAP_RAW_ZOOM;
    staged.interface_id = MINIMAP_INTERFACE;
    staged.component_id = MINIMAP_COMPONENT;
    *out = staged;
}

void interface_pointer_clear(rs3_pointer_candidate *out)
{
    memset(out, 0, sizeof *out);
    out->status = RS3_UNAVAILABLE;
    out->reason = RS3_UI_FRAME_UNAVAILABLE;
    out->raw_reference = -1;
    out->raw_item_id = -1;
    out->raw_arg1 = -1;
    out->raw_arg2 = -1;
    out->raw_menu_state = -1;
}

/** Pin manager/record loads and the active menu backend's selector/open/close instructions. */
static int pointer_code_matches(rs3_context *context)
{
    static const ui_code_guard guards[] = {
        {POINTER_MANAGER_GUARD_RVA, 7, {0x48, 0x8b, 0x81, 0x38, 0x99, 0x01, 0x00}},
        {POINTER_RECORD_GUARD_RVA, 7, {0x48, 0x8b, 0x86, 0x00, 0x14, 0x00, 0x00}},
        {0x391d3f, 7, {0x80, 0xb9, 0x28, 0x14, 0x00, 0x00, 0x00}},
        {0x391d52, 7, {0xc6, 0x81, 0xb0, 0x17, 0x00, 0x00, 0x01}},
        {0x392689, 7, {0x44, 0x88, 0xb3, 0xb0, 0x17, 0x00, 0x00}},
    };
    for (unsigned index = 0; index < sizeof guards / sizeof *guards; index++)
    {
        const ui_code_guard *guard = &guards[index];
        if (!profile_code_matches(context, guard->rva, guard->bytes, guard->size))
        {
            return 0;
        }
    }
    return 1;
}

/** Select the active native menu backend; neither byte grants click permission. */
static int pointer_read_menu_state(rs3_context *context, uint64_t manager, unsigned char *mode,
                                   unsigned char *state)
{
    if (!memory_read(context, manager + POINTER_MENU_MODE_OFFSET, mode, sizeof *mode) || *mode > 1)
    {
        return 0;
    }
    uint32_t offset = *mode ? POINTER_MODERN_MENU_OFFSET : POINTER_LEGACY_MENU_OFFSET;
    return memory_read(context, manager + offset, state, sizeof *state) && *state <= 1;
}

/** Copy a bounded client string. The caller double-checks the complete owning record. */
static int pointer_read_text(rs3_context *context, const unsigned char *header,
                             char text[POINTER_TEXT_CAPACITY])
{
    unsigned char tag = header[POINTER_TEXT_TAG_OFFSET];
    size_t length;
    if (tag & POINTER_TEXT_HEAP_FLAG)
    {
        uint64_t pointer = decode_u64(header);
        uint64_t size = decode_u64(header + sizeof(uint64_t));
        if (!is_valid_remote_pointer(pointer) || size >= POINTER_TEXT_CAPACITY)
        {
            return 0;
        }
        length = (size_t)size;
        char after[POINTER_TEXT_CAPACITY];
        if (length &&
            (!memory_read(context, pointer, text, length) ||
             !memory_read(context, pointer, after, length) || memcmp(text, after, length)))
        {
            return 0;
        }
    }
    else
    {
        if (tag >= POINTER_TEXT_HEADER_BYTES)
        {
            return 0;
        }
        length = POINTER_TEXT_TAG_OFFSET - tag;
        memcpy(text, header, length);
    }
    text[length] = '\0';
    return 1;
}

void interface_pointer_stage(rs3_context *context, uint64_t world_state, rs3_pointer_candidate *out)
{
    interface_pointer_clear(out);
    out->reason = RS3_UI_UNSUPPORTED_PROFILE;
    if (!profile_uses_primary_layout(context->target.profile) || !pointer_code_matches(context))
    {
        return;
    }
    out->reason = RS3_UI_READ_FAILED;
    uint64_t manager, owner, record, manager_after, owner_after, record_after;
    uint32_t state, state_after;
    unsigned char menu_mode, menu_mode_after, menu_state, menu_state_after;
    if (!world_state ||
        !memory_read(context, world_state + LAYOUT_GAME_STATE_OFFSET, &state, sizeof state) ||
        state != LAYOUT_IN_GAME_STATE ||
        !memory_read_pointer(context, world_state + POINTER_MANAGER_OFFSET, &manager) || !manager ||
        !memory_read_pointer(context, manager + POINTER_OWNER_OFFSET, &owner) ||
        owner != world_state ||
        !pointer_read_menu_state(context, manager, &menu_mode, &menu_state) ||
        !memory_read_pointer(context, manager + POINTER_RECORD_OFFSET, &record))
    {
        return;
    }
    rs3_pointer_candidate staged;
    interface_pointer_clear(&staged);
    staged.raw_menu_state = menu_state;
    staged.flags = RS3_POINTER_RAW_MENU;
    if (menu_mode)
    {
        staged.flags |= RS3_POINTER_MODERN_MENU;
    }
    if (record)
    {
        unsigned char before[POINTER_RECORD_BYTES], after[POINTER_RECORD_BYTES];
        if (!memory_read(context, record, before, sizeof before) ||
            !pointer_read_text(context, before, staged.name) ||
            !pointer_read_text(context, before + POINTER_VERB_OFFSET, staged.verb) ||
            !memory_read(context, record, after, sizeof after) ||
            memcmp(before, after, sizeof before))
        {
            return;
        }
        uint64_t descriptor = decode_u64(before + POINTER_TYPE_OFFSET);
        if (descriptor < context->target.module_base ||
            descriptor - context->target.module_base >= context->target.module_size)
        {
            return;
        }
        staged.raw_type_rva = (uint32_t)(descriptor - context->target.module_base);
        staged.raw_reference = decode_i32(before + POINTER_REFERENCE_OFFSET);
        staged.raw_item_id = decode_i32(before + POINTER_ITEM_OFFSET);
        staged.raw_arg1 = decode_i32(before + POINTER_ARG1_OFFSET);
        staged.raw_arg2 = decode_i32(before + POINTER_ARG2_OFFSET);
        staged.flags |= RS3_POINTER_RAW_RECORD | RS3_POINTER_RAW_TEXT | RS3_POINTER_RAW_TYPE;
    }
    if (!memory_read_pointer(context, world_state + POINTER_MANAGER_OFFSET, &manager_after) ||
        manager_after != manager ||
        !memory_read_pointer(context, manager + POINTER_OWNER_OFFSET, &owner_after) ||
        owner_after != owner ||
        !memory_read_pointer(context, manager + POINTER_RECORD_OFFSET, &record_after) ||
        record_after != record ||
        !pointer_read_menu_state(context, manager, &menu_mode_after, &menu_state_after) ||
        menu_mode_after != menu_mode || menu_state_after != menu_state ||
        !memory_read(context, world_state + LAYOUT_GAME_STATE_OFFSET, &state_after,
                     sizeof state_after) ||
        state_after != state)
    {
        return;
    }
    staged.observed_ns = clock_monotonic_ns();
    staged.status = RS3_PARTIAL;
    staged.reason = RS3_UI_UNVALIDATED_SOURCE;
    *out = staged;
}

void interface_clear(rs3_snapshot *snapshot)
{
    interface_pointer_clear(&snapshot->pointer_candidate);
    interface_minimap_clear(&snapshot->minimap_candidate);
    memset(&snapshot->interface_info, 0, sizeof snapshot->interface_info);
    memset(snapshot->interfaces, 0, sizeof snapshot->interfaces);
    memset(snapshot->action_bar, 0, sizeof snapshot->action_bar);
    snapshot->interface_info.status = RS3_UNAVAILABLE;
    snapshot->interface_info.reason = RS3_UI_FRAME_UNAVAILABLE;
}

/** Cache each selected variable once, with a second full pass before publication. */
static const interface_variable *get_variable(rs3_context *context, interface_variables *variables,
                                              uint32_t id)
{
    for (unsigned index = 0; index < variables->count; index++)
    {
        if (variables->entries[index].id == id)
        {
            return &variables->entries[index];
        }
    }
    if (variables->count >= MAX_INTERFACE_VARIABLES)
    {
        return NULL;
    }
    interface_variable *entry = &variables->entries[variables->count++];
    entry->id = id;
    entry->readable = variables->available && variable_table_find(context, &variables->table, id,
                                                                  &entry->value, &entry->present);
    if (entry->readable && entry->present &&
        (entry->value < INT32_MIN || entry->value > UINT32_MAX))
    {
        entry->readable = 0;
    }
    return entry;
}

/** Verify values as well as keys/header, including absent-to-present transitions. */
static int variables_unchanged(rs3_context *context, const interface_variables *variables,
                               uint64_t header)
{
    if (!variables->available || !variable_table_unchanged(context, header, &variables->table))
    {
        return 0;
    }
    for (unsigned index = 0; index < variables->count; index++)
    {
        const interface_variable *entry = &variables->entries[index];
        int present = 0;
        int64_t value = 0;
        if (!entry->readable ||
            !variable_table_find(context, &variables->table, entry->id, &value, &present) ||
            present != entry->present || (present && value != entry->value))
        {
            return 0;
        }
    }
    return variable_table_unchanged(context, header, &variables->table);
}

static uint32_t variable_reason(const interface_variable *entry)
{
    return entry == NULL || !entry->readable ? RS3_UI_READ_FAILED
           : !entry->present                 ? RS3_UI_NOT_SET
                                             : RS3_UI_CONFIRMED;
}

/** Resolve only unique compact metadata matches; upgrades sharing an ID stay unknown. */
static void decode_definition(const rs3_context *context, rs3_action_bar_slot *slot)
{
    if (slot->content_type == 7)
    {
        const char *name = NULL;
        switch (slot->content_id)
        {
            case 38:
                slot->ability_struct_id = 14594;
                name = "Deflect Magic";
                break;
            case 39:
                slot->ability_struct_id = 14595;
                name = "Deflect Ranged";
                break;
            case 40:
                slot->ability_struct_id = 14596;
                name = "Deflect Melee";
                break;
            case 49:
                slot->ability_struct_id = 14607;
                name = "Soul Split";
                break;
        }
        if (name != NULL)
        {
            snprintf(slot->name, sizeof slot->name, "%s", name);
            slot->flags |= RS3_BAR_PRAYER_KNOWN;
            slot->reason = RS3_UI_CONFIRMED;
        }
        return;
    }
    unsigned matches = 0;
    uint32_t struct_id = 0;
    for (unsigned index = 0; index < sizeof ability_definitions / sizeof *ability_definitions;
         index++)
    {
        const slot_definition *definition = &ability_definitions[index];
        if (slot->content_type == definition->type && slot->content_id == (int32_t)definition->id)
        {
            matches++;
            struct_id = definition->struct_id;
        }
    }
    if (matches != 1)
    {
        return;
    }
    slot->ability_struct_id = (int32_t)struct_id;
    slot->flags |= RS3_BAR_ABILITY_KNOWN;
    slot->reason = RS3_UI_CONFIRMED;
    const item_catalog *catalog = &context->inventory->catalog;
    for (uint32_t index = 0; index < catalog->ability_count; index++)
    {
        catalog_ability_definition definition;
        catalog_get_ability(catalog, index, &definition);
        if (definition.struct_id == struct_id)
        {
            catalog_copy_name(catalog, definition.name_offset, slot->name);
            break;
        }
    }
}

static void decode_slot(rs3_context *context, interface_variables *variables,
                        rs3_action_bar_slot *slot)
{
    unsigned preset_index = slot->preset_bar - 1;
    unsigned slot_index = slot->slot - 1;
    slot->source_var = packed_bases[preset_index] + slot_index;
    slot->object_var = object_bases[preset_index] + slot_index;
    if (preset_index < 5 && slot_index >= FIRST_EXTENDED_SLOT)
    {
        slot->source_var =
            MAIN_EXTRA_SLOT_FIRST_VAR + preset_index * 2 + slot_index - FIRST_EXTENDED_SLOT;
        slot->object_var =
            MAIN_EXTRA_OBJECT_FIRST_VAR + preset_index * 2 + slot_index - FIRST_EXTENDED_SLOT;
    }
    const interface_variable *packed = get_variable(context, variables, slot->source_var);
    const interface_variable *object = get_variable(context, variables, slot->object_var);
    slot->reason = variable_reason(packed);
    if (slot->reason != RS3_UI_CONFIRMED)
    {
        return;
    }
    slot->raw_packed = packed->value;
    slot->flags |= RS3_BAR_PACKED_KNOWN;
    slot->content_type = ((uint32_t)packed->value >> PACKED_TYPE_SHIFT) & PACKED_TYPE_MASK;
    slot->content_id = ((uint32_t)packed->value >> PACKED_ID_SHIFT) & PACKED_ID_MASK;
    slot->reason = RS3_UI_CONTENT_UNMAPPED;
    if (variable_reason(object) == RS3_UI_CONFIRMED)
    {
        slot->raw_object = object->value;
        slot->flags |= RS3_BAR_OBJECT_KNOWN;
        if (slot->content_type == 10 && object->value >= 0 && object->value <= INT32_MAX)
        {
            slot->item_id = (int32_t)object->value;
            slot->flags |= RS3_BAR_ITEM_KNOWN;
            slot->reason = RS3_UI_CONFIRMED;
            catalog_item_definition definition;
            if (catalog_find_item(&context->inventory->catalog, slot->item_id, &definition))
            {
                catalog_copy_name(&context->inventory->catalog, definition.name_offset, slot->name);
            }
            return;
        }
    }
    decode_definition(context, slot);
}

static void decode_binding(rs3_context *context, interface_variables *variables,
                           rs3_action_bar_slot *slot)
{
    unsigned display_index = slot->display_bar - 1;
    unsigned slot_index = slot->slot - 1;
    slot->key_var = key_groups[display_index][slot_index / 4];
    slot->modifier_var = modifier_groups[display_index];
    const interface_variable *keys = get_variable(context, variables, slot->key_var);
    const interface_variable *modifiers = get_variable(context, variables, slot->modifier_var);
    slot->binding_reason = variable_reason(keys);
    if (slot->binding_reason != RS3_UI_CONFIRMED)
    {
        return;
    }
    slot->raw_key_packed = keys->value;
    slot->key_code = ((uint32_t)keys->value >> ((slot_index % 4) * 8)) & 255u;
    slot->flags |= RS3_BAR_KEY_KNOWN;
    slot->binding_reason = variable_reason(modifiers);
    if (slot->binding_reason != RS3_UI_CONFIRMED)
    {
        return;
    }
    slot->raw_modifier_packed = modifiers->value;
    slot->modifier_code = ((uint32_t)modifiers->value >> (slot_index * 2)) & 3u;
    slot->flags |= RS3_BAR_MODIFIER_KNOWN;
    slot->binding_reason = RS3_UI_KEY_UNMAPPED;
    if (slot->key_code >= FIRST_FUNCTION_KEY && slot->key_code <= LAST_FUNCTION_KEY &&
        (slot->modifier_code == 0 || slot->modifier_code == GAME_MODIFIER_CONTROL))
    {
        slot->key_modifiers = slot->modifier_code == GAME_MODIFIER_CONTROL ? 2 : 0;
        slot->flags |= RS3_BAR_CHORD_KNOWN;
        slot->binding_reason = RS3_UI_CONFIRMED;
    }
}

void interface_stage(rs3_context *context, rs3_snapshot *snapshot, uint64_t player_address,
                     uint64_t client_address)
{
    interface_clear(snapshot);
    rs3_interface_info *info = &snapshot->interface_info;
    info->interface_count = RS3_REQUIRED_INTERFACES;
    for (unsigned index = 0; index < RS3_REQUIRED_INTERFACES; index++)
    {
        snapshot->interfaces[index] =
            (rs3_interface_observation){index + 1, RS3_UI_UNMAPPED, -1, -1};
    }
    info->reason = RS3_UI_UNSUPPORTED_PROFILE;
    int primary_profile = profile_uses_primary_layout(context->target.profile);
    if (!primary_profile && context->target.profile != &profile_compatibility)
    {
        return;
    }
    info->status = RS3_PARTIAL;
    info->reason =
        RS3_UI_UNMAPPED; /* Other dialogs, preset visibility and options remain unmapped. */
    if (primary_profile)
    {
        stage_ui_roots(context, snapshot, client_address);
        uint64_t pointer_world = 0;
        if (memory_read_pointer(context, client_address + LAYOUT_STATE_POINTER_OFFSET,
                                &pointer_world))
        {
            interface_pointer_stage(context, pointer_world, &snapshot->pointer_candidate);
            interface_minimap_stage(context, pointer_world, &snapshot->minimap_candidate);
        }
    }
    uint64_t headers[2] = {player_address + LAYOUT_PLAYER_VARIABLE_TABLE_OFFSET,
                           client_address + LAYOUT_CLIENT_VARIABLE_TABLE_OFFSET};
    interface_variables variables[2] = {0};
    for (unsigned index = 0; index < 2; index++)
    {
        variables[index].available =
            variable_table_open(context, headers[index], &variables[index].table);
    }
    const interface_variable *presets = get_variable(context, &variables[0], DISPLAY_PRESETS_VAR);
    if (variable_reason(presets) != RS3_UI_CONFIRMED)
    {
        info->reason = variable_reason(presets);
        return;
    }
    for (unsigned display_index = 0; display_index < RS3_DISPLAYED_ACTION_BARS; display_index++)
    {
        uint32_t preset = ((uint32_t)presets->value >> (display_index * 5)) & 31u;
        for (unsigned slot_index = 0; slot_index < RS3_ACTION_BAR_SLOTS; slot_index++)
        {
            rs3_action_bar_slot *slot = &snapshot->action_bar[info->action_bar_count++];
            slot->display_bar = display_index + 1;
            slot->slot = slot_index + 1;
            slot->content_id = -1;
            slot->item_id = -1;
            slot->ability_struct_id = -1;
            slot->reason = RS3_UI_NOT_SET;
            if (preset > 0 && preset <= STORED_BAR_COUNT)
            {
                slot->preset_bar = preset;
                slot->flags |= RS3_BAR_PRESET_KNOWN;
                decode_slot(context, &variables[0], slot);
            }
            decode_binding(context, &variables[1], slot);
        }
    }
    int stable_player = variables_unchanged(context, &variables[0], headers[0]);
    int stable_client = variables_unchanged(context, &variables[1], headers[1]);
    int all_slots_read = 1;
    for (unsigned index = 0; index < info->action_bar_count; index++)
    {
        rs3_action_bar_slot *slot = &snapshot->action_bar[index];
        if (!stable_player)
        {
            slot->flags &= RS3_BAR_KEY_KNOWN | RS3_BAR_MODIFIER_KNOWN | RS3_BAR_CHORD_KNOWN;
            slot->reason = RS3_UI_READ_FAILED;
        }
        if (!stable_client)
        {
            slot->flags &= ~(RS3_BAR_KEY_KNOWN | RS3_BAR_MODIFIER_KNOWN | RS3_BAR_CHORD_KNOWN);
            slot->binding_reason = RS3_UI_READ_FAILED;
        }
        if (!(slot->flags & RS3_BAR_PACKED_KNOWN))
        {
            all_slots_read = 0;
        }
    }
    info->action_bar_complete = (uint32_t)all_slots_read;
}
