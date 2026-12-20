/* Native action-bar decoding, domain consistency and explicit unknown UI state. */
#include "fixture.h"

#include <string.h>

#include "interface.h"

#define INTERFACE_NODES       0xb00000ull
#define INTERFACE_NODE_COUNT  40u
#define PRESET_NODE           INTERFACE_NODES
#define PACKED_NODES          (INTERFACE_NODES + FIXTURE_VARIABLE_NODE_BYTES)
#define OBJECT_NODES          (PACKED_NODES + RS3_ACTION_BAR_SLOTS * FIXTURE_VARIABLE_NODE_BYTES)
#define KEY_NODE              (OBJECT_NODES + RS3_ACTION_BAR_SLOTS * FIXTURE_VARIABLE_NODE_BYTES)
#define MODIFIER_NODE         (KEY_NODE + FIXTURE_VARIABLE_NODE_BYTES)
#define FIRST_ADDITIONAL_SLOT RS3_ACTION_BAR_SLOTS

#define UI_MANAGER            0xb10000ull
#define UI_CACHE              0xb20000ull
#define UI_RECORDS            0xb30000ull
#define UI_NODE               0xb40000ull
#define UI_VALUE              0xb40100ull
#define UI_BUCKETS            0xb50000ull
#define UI_CACHE_RECORD_COUNT 1478u
#define UI_BANK_KEY           ((1477u << 16) | 706u)
#define UI_ENRAGE_KEY         ((1477u << 16) | 748u)
#define UI_COMPONENTS         0xb60000ull
#define UI_HEADING            0xb70000ull
#define UI_TEXT_HEAP          0xb80000ull

static fixture *prayer_bar_fixture(void);

/** Add independently pinned instruction fixtures and an attached bank root. */
static fixture *bank_fixture(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    static const unsigned char thunk[] = {0x48, 0x83, 0xc1, 0x28, 0xe9, 0xc7, 0x90, 0x8a, 0};
    static const unsigned char getter[] = {0x48, 0x83, 0xec, 0x28, 0x4c, 0x8b, 0x41, 0x18,
                                           0x48, 0x8b, 0x41, 0x20, 0x49, 0x2b, 0xc0, 0x48,
                                           0xc1, 0xf8, 0x04, 0x3b, 0xd0, 0x7d, 0x11, 0x48,
                                           0x63, 0xc2, 0x48, 0xc1, 0xe0, 0x04, 0x49, 0x03};
    static const unsigned char buckets[] = {0x41, 0x8b, 0x8e, 0x10, 0x01, 0, 0,
                                            0x4d, 0x8b, 0x8e, 0x08, 0x01, 0, 0};
    static const unsigned char child[] = {0x8b, 0x50, 0x0c};
    const unsigned char *code[] = {thunk, getter, buckets, child};
    const uint32_t addresses[] = {0x3c7f90, 0xc71060, 0x3ca949, 0x3ca9a7};
    const size_t sizes[] = {sizeof thunk, sizeof getter, sizeof buckets, sizeof child};
    for (unsigned index = 0; index < 4; index++)
    {
        uint64_t address = FIXTURE_MODULE_BASE + addresses[index];
        fixture_add_block(test_fixture, address, sizes[index]);
        memcpy(fixture_bytes(test_fixture, address, sizes[index]), code[index], sizes[index]);
    }
    fixture_add_block(test_fixture, UI_MANAGER, 0x160);
    fixture_add_block(test_fixture, UI_CACHE, UI_CACHE_RECORD_COUNT * 16);
    fixture_add_block(test_fixture, UI_RECORDS, 0x300);
    fixture_add_block(test_fixture, UI_NODE, 0x100);
    fixture_add_block(test_fixture, UI_VALUE, 0x100);
    fixture_add_block(test_fixture, UI_BUCKETS, 4 * 8);
    fixture_put_u64(test_fixture, FIXTURE_WORLD + 0x19910, UI_MANAGER);
    fixture_put_u64(test_fixture, UI_MANAGER, FIXTURE_MODULE_BASE + 0x15382c8);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x10, FIXTURE_MODULE_BASE + 0x15382e8);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x50, UI_CACHE);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x58, UI_CACHE + UI_CACHE_RECORD_COUNT * 16);
    fixture_put_u64(test_fixture, UI_CACHE + 1477 * 16 + 8, UI_RECORDS);
    fixture_put_u32(test_fixture, UI_RECORDS, 1477);
    fixture_put_u64(test_fixture, UI_CACHE + 517 * 16 + 8, UI_RECORDS + 0x100);
    fixture_put_u32(test_fixture, UI_RECORDS + 0x100, 517);
    fixture_put_u32(test_fixture, UI_MANAGER + 0xf8, 1477);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x118, UI_BUCKETS);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x120, 3);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 1);
    fixture_put_u64(test_fixture, UI_BUCKETS + (UI_BANK_KEY % 3) * 8, UI_NODE);
    fixture_put_u64(test_fixture, UI_BUCKETS + 3 * 8, UINT64_MAX);
    fixture_put_u32(test_fixture, UI_NODE, UI_BANK_KEY);
    fixture_put_u64(test_fixture, UI_NODE + 16, UI_VALUE);
    fixture_put_u32(test_fixture, UI_VALUE + 12, 517);
    return test_fixture;
}

/** Write an observed small-string representation without a game call. */
static void set_heading(fixture *test_fixture, const char *text)
{
    size_t size = strlen(text);
    assert(size <= 23);
    unsigned char *field = fixture_bytes(test_fixture, UI_HEADING + 0x190, 24);
    memset(field, 0, 24);
    memcpy(field, text, size);
    field[23] = (unsigned char)(23 - size);
}

static fixture *enrage_fixture(void)
{
    fixture *test_fixture = bank_fixture();
    fixture_add_block(test_fixture, UI_COMPONENTS, 46 * 24);
    fixture_add_block(test_fixture, UI_HEADING, 0x1a8);
    fixture_add_block(test_fixture, UI_TEXT_HEAP, 65);
    fixture_put_u64(test_fixture, UI_CACHE + 720 * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(test_fixture, UI_RECORDS + 0x200, 720);
    fixture_put_u64(test_fixture, UI_RECORDS + 0x208, UI_COMPONENTS);
    fixture_put_u64(test_fixture, UI_RECORDS + 0x210, UI_COMPONENTS + 46 * 24);
    fixture_put_u64(test_fixture, UI_COMPONENTS + 3 * 24 + 16, UI_HEADING);
    fixture_put_u64(test_fixture, UI_HEADING, FIXTURE_MODULE_BASE + 0x1530678);
    fixture_put_u32(test_fixture, UI_HEADING + 0x18, 3u << 16 | 720u);
    set_heading(test_fixture, "Choose initial enrage.");
    assert(UI_BANK_KEY % 3 == UI_ENRAGE_KEY % 3);
    fixture_put_u64(test_fixture, UI_NODE + 24, UI_NODE + 0x80);
    fixture_put_u32(test_fixture, UI_NODE + 0x80, UI_ENRAGE_KEY);
    fixture_put_u64(test_fixture, UI_NODE + 0x80 + 16, UI_VALUE + 0x80);
    fixture_put_u32(test_fixture, UI_VALUE + 0x80 + 12, 720);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 2);
    return test_fixture;
}

static fixture *prayer_bar_fixture(void)
{
    fixture *test_fixture = fixture_create_inventory();
    fixture_add_block(test_fixture, INTERFACE_NODES,
                      INTERFACE_NODE_COUNT * FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, PRESET_NODE, 10160, 6u << 5);
    static const uint32_t prayer_ids[4] = {38, 39, 49, 40};
    for (unsigned index = 0; index < RS3_ACTION_BAR_SLOTS; index++)
    {
        uint32_t value = index < 4 ? (7u << 17) | (prayer_ids[index] << 4) : 0;
        fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE,
                             PACKED_NODES + index * FIXTURE_VARIABLE_NODE_BYTES, 5265 + index,
                             value);
        fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE,
                             OBJECT_NODES + index * FIXTURE_VARIABLE_NODE_BYTES, 5335 + index,
                             UINT32_MAX);
    }
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, KEY_NODE, 4997, 0x04030201);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, MODIFIER_NODE, 5011, 0x000000aa);
    return test_fixture;
}

static void four_curse_bindings(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    assert(fixture_decode(test_fixture));
    const rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(snapshot->interface_info.action_bar_count == RS3_MAX_ACTION_BAR_SLOTS);
    static const uint32_t prayer_structs[4] = {14594, 14595, 14607, 14596};
    for (unsigned index = 0; index < 4; index++)
    {
        const rs3_action_bar_slot *slot = &snapshot->action_bar[FIRST_ADDITIONAL_SLOT + index];
        assert(slot->display_bar == 2 && slot->preset_bar == 6 && slot->slot == index + 1);
        assert(slot->flags & RS3_BAR_PRAYER_KNOWN);
        assert(slot->flags & RS3_BAR_CHORD_KNOWN);
        assert(slot->ability_struct_id == (int32_t)prayer_structs[index]);
        assert(slot->key_code == index + 1 && slot->key_modifiers == 2);
        assert(slot->key_var == 4997 && slot->modifier_var == 5011);
    }
    /* Missing modifier entries on other rows never become explicit no-modifier chords. */
    assert(!(snapshot->action_bar[0].flags & RS3_BAR_MODIFIER_KNOWN));
    assert(!(snapshot->action_bar[0].flags & RS3_BAR_CHORD_KNOWN));
    fixture_destroy(test_fixture);
}

static void items_moves_and_preset_switches(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    fixture_put_u32(test_fixture, PACKED_NODES + 8, 10u << 17);
    fixture_put_u32(test_fixture, OBJECT_NODES + 8, FIXTURE_ITEM_BREW_6);
    assert(fixture_decode(test_fixture));
    rs3_action_bar_slot *slot = &test_fixture->snapshot->action_bar[FIRST_ADDITIONAL_SLOT];
    assert(slot->flags & RS3_BAR_ITEM_KNOWN);
    assert(slot->item_id == FIXTURE_ITEM_BREW_6);
    assert(strcmp(slot->name, "Test brew (6)") == 0);
    /* Content changes in the same display slot keep that row's binding. */
    fixture_put_u32(test_fixture, OBJECT_NODES + 8, FIXTURE_ITEM_BREW_5);
    assert(fixture_decode(test_fixture));
    assert(slot->item_id == FIXTURE_ITEM_BREW_5 && slot->key_code == 1);
    fixture_put_u32(test_fixture, PRESET_NODE + 8, 31u << 5);
    assert(fixture_decode(test_fixture));
    assert(!(slot->flags & RS3_BAR_PRESET_KNOWN));
    assert(!(slot->flags & RS3_BAR_ITEM_KNOWN));
    assert(slot->item_id == -1 && slot->name[0] == 0);
    fixture_destroy(test_fixture);
}

static void changing_domains_clear_only_their_own_validity(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    fixture_mutate_on_read(test_fixture, PACKED_NODES, 2, PACKED_NODES + 8, 0);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    rs3_action_bar_slot *slot = &test_fixture->snapshot->action_bar[FIRST_ADDITIONAL_SLOT];
    assert(!(slot->flags & RS3_BAR_PRAYER_KNOWN));
    assert(slot->flags & RS3_BAR_CHORD_KNOWN);
    assert(slot->reason == RS3_UI_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    fixture_mutate_on_read(test_fixture, KEY_NODE, 2, KEY_NODE + 8, 0x04030205);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(!(slot->flags & RS3_BAR_CHORD_KNOWN));
    assert(slot->binding_reason == RS3_UI_READ_FAILED);
    fixture_destroy(test_fixture);
}

static void unsupported_codes_remain_raw(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    fixture_put_u32(test_fixture, KEY_NODE + 8, 0x040302ff);
    assert(fixture_decode(test_fixture));
    const rs3_action_bar_slot *slot = &test_fixture->snapshot->action_bar[FIRST_ADDITIONAL_SLOT];
    assert(slot->flags & RS3_BAR_KEY_KNOWN);
    assert(slot->key_code == 255);
    assert(!(slot->flags & RS3_BAR_CHORD_KNOWN));
    assert(slot->binding_reason == RS3_UI_KEY_UNMAPPED);
    fixture_destroy(test_fixture);
}

static void oversized_packed_values_are_rejected(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    fixture_put_u32(test_fixture, KEY_NODE + 32, 1); /* Numeric int64 node tag. */
    fixture_put_u64(test_fixture, KEY_NODE + 8, 0x100000001ull);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    const rs3_action_bar_slot *slot = &test_fixture->snapshot->action_bar[FIRST_ADDITIONAL_SLOT];
    assert(!(slot->flags & RS3_BAR_KEY_KNOWN));
    assert(slot->binding_reason == RS3_UI_READ_FAILED);
    assert(slot->flags & RS3_BAR_PRAYER_KNOWN);
    fixture_destroy(test_fixture);
}

static void ui_unknown_and_frame_reset(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    assert(fixture_decode(test_fixture));
    const rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(snapshot->interface_info.interface_count == RS3_REQUIRED_INTERFACES);
    assert(snapshot->interface_info.open_complete == 0);
    for (unsigned index = 0; index < RS3_REQUIRED_INTERFACES; index++)
    {
        assert(snapshot->interfaces[index].open == -1);
        assert(snapshot->interfaces[index].interface_id == -1);
        assert(snapshot->interfaces[index].reason ==
               (uint32_t)(index == RS3_UI_BANK_PRESET - 1 || index == RS3_UI_ENRAGE - 1
                              ? RS3_UI_UNSUPPORTED_PROFILE
                              : RS3_UI_UNMAPPED));
    }
    interface_clear(test_fixture->snapshot);
    assert(snapshot->interface_info.action_bar_count == 0);
    assert(snapshot->interface_info.status == RS3_UNAVAILABLE);
    assert(snapshot->action_bar[FIRST_ADDITIONAL_SLOT].flags == 0);
    fixture_destroy(test_fixture);
    /* Compatibility Mode decodes action bars from the same server variables, but leaves the
     * primary-only UI roots unmapped. */
    test_fixture = prayer_bar_fixture();
    test_fixture->context->target.profile = &profile_compatibility;
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    snapshot = test_fixture->snapshot;
    assert(snapshot->interface_info.status == RS3_PARTIAL);
    assert(snapshot->interface_info.action_bar_count == RS3_MAX_ACTION_BAR_SLOTS);
    for (unsigned index = 0; index < RS3_REQUIRED_INTERFACES; index++)
    {
        assert(snapshot->interfaces[index].reason == RS3_UI_UNMAPPED);
        assert(snapshot->interfaces[index].interface_id == -1);
    }
    int prayer_slots = 0;
    for (unsigned index = 0; index < snapshot->interface_info.action_bar_count; index++)
    {
        if (snapshot->action_bar[index].flags & RS3_BAR_PACKED_KNOWN &&
            snapshot->action_bar[index].content_type == 7)
        {
            prayer_slots++;
        }
    }
    assert(prayer_slots == 4);
    fixture_destroy(test_fixture);
}

static void bank_attachment_is_distinct_from_cached_presence(void)
{
    fixture *test_fixture = bank_fixture();
    assert(fixture_decode(test_fixture));
    const rs3_interface_observation *bank =
        &test_fixture->snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    assert(bank->interface_id == 517 && bank->open == 1 && bank->reason == RS3_UI_CONFIRMED);
    assert(test_fixture->snapshot->interface_info.open_complete == 0);
    /* Keep the bank loaded in the cache, but remove its actual attachment. */
    fixture_put_u64(test_fixture, UI_BUCKETS + (UI_BANK_KEY % 3) * 8, 0);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 0);
    assert(fixture_decode(test_fixture));
    assert(bank->interface_id == 517 && bank->open == 0 && bank->reason == RS3_UI_CONFIRMED);
    fixture_destroy(test_fixture);
}

static void bank_rejects_torn_cycles_and_reused_manager(void)
{
    fixture *test_fixture = bank_fixture();
    fixture_mutate_on_read(test_fixture, UI_VALUE, 2, UI_VALUE + 12, 518);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    const rs3_interface_observation *bank =
        &test_fixture->snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    fixture_put_u32(test_fixture, UI_VALUE + 12, 517);
    fixture_put_u64(test_fixture, UI_NODE + 24, UI_NODE);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_put_u64(test_fixture, UI_NODE + 24, 0);
    fixture_mutate_on_read(test_fixture, FIXTURE_WORLD + 0x19910, 2, FIXTURE_WORLD + 0x19910, 0);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_destroy(test_fixture);
}

static void bank_requires_guards_root_and_bounded_complete_graph(void)
{
    fixture *test_fixture = bank_fixture();
    const rs3_interface_observation *bank =
        &test_fixture->snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 513);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 2); /* Count mismatch, not absence. */
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 1);
    fixture_put_u32(test_fixture, UI_MANAGER + 0xf8, 999);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_UNMAPPED);
    fixture_put_u32(test_fixture, UI_MANAGER + 0xf8, 1477);
    fixture_put_u32(test_fixture, FIXTURE_MODULE_BASE + 0x3c7f90, 0);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_UNSUPPORTED_PROFILE);
    fixture_destroy(test_fixture);
}

static void enrage_requires_heading_not_just_generic_dialog_id(void)
{
    fixture *test_fixture = enrage_fixture();
    assert(fixture_decode(test_fixture));
    const rs3_interface_observation *enrage =
        &test_fixture->snapshot->interfaces[RS3_UI_ENRAGE - 1];
    assert(enrage->open == 1 && enrage->interface_id == 720 && enrage->reason == RS3_UI_CONFIRMED);
    set_heading(test_fixture, "Another choice menu");
    assert(fixture_decode(test_fixture));
    assert(enrage->open == -1 && enrage->reason == RS3_UI_UNMAPPED);
    /* A cached dialog does not remain open after its attachment is removed. */
    set_heading(test_fixture, "Choose initial enrage.");
    fixture_put_u64(test_fixture, UI_NODE + 24, 0);
    fixture_put_u64(test_fixture, UI_MANAGER + 0x128, 1);
    assert(fixture_decode(test_fixture));
    assert(enrage->open == 0 && enrage->reason == RS3_UI_CONFIRMED);
    fixture_destroy(test_fixture);
}

static void enrage_rejects_torn_and_oversized_heading(void)
{
    fixture *test_fixture = enrage_fixture();
    fixture_mutate_on_read(test_fixture, UI_HEADING + 0x190, 2, UI_HEADING + 0x190, 0);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    const rs3_interface_observation *enrage =
        &test_fixture->snapshot->interfaces[RS3_UI_ENRAGE - 1];
    assert(enrage->open == -1 && enrage->reason == RS3_UI_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    const char *heading = "Choose initial enrage.";
    memcpy(fixture_bytes(test_fixture, UI_TEXT_HEAP, strlen(heading)), heading, strlen(heading));
    fixture_put_u64(test_fixture, UI_HEADING + 0x190, UI_TEXT_HEAP);
    fixture_put_u64(test_fixture, UI_HEADING + 0x198, strlen(heading));
    fixture_put_u64(test_fixture, UI_HEADING + 0x1a0, 0x8000000000000040ull);
    assert(fixture_decode(test_fixture));
    assert(enrage->open == 1 && enrage->reason == RS3_UI_CONFIRMED);
    fixture_put_u64(test_fixture, UI_HEADING + 0x198, 65);
    assert(fixture_decode(test_fixture));
    assert(enrage->open == -1 && enrage->reason == RS3_UI_READ_FAILED);
    fixture_destroy(test_fixture);
}

static void ui_rejects_duplicate_keys_and_changing_vtable(void)
{
    fixture *test_fixture = enrage_fixture();
    fixture_put_u32(test_fixture, UI_NODE + 0x80, UI_BANK_KEY);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(test_fixture->snapshot->interfaces[RS3_UI_BANK_PRESET - 1].open == -1);
    fixture_put_u32(test_fixture, UI_NODE + 0x80, UI_ENRAGE_KEY);
    fixture_mutate_on_read(test_fixture, UI_MANAGER, 2, UI_MANAGER, 0);
    interface_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(test_fixture->snapshot->interfaces[RS3_UI_BANK_PRESET - 1].open == -1);
    assert(test_fixture->snapshot->interfaces[RS3_UI_ENRAGE - 1].open == -1);
    fixture_destroy(test_fixture);
}

static void caller_owned_copy_contract(void)
{
    fixture *test_fixture = prayer_bar_fixture();
    assert(fixture_decode(test_fixture));
    rs3_action_bar_slot output[RS3_MAX_ACTION_BAR_SLOTS];
    memset(output, 0x5a, sizeof output);
    uint32_t required = 0;
    assert(rs3_snapshot_action_bar(test_fixture->snapshot, output, 1, &required) == RS3_E_BUFFER);
    assert(required == RS3_MAX_ACTION_BAR_SLOTS && output[0].flags == 0x5a5a5a5a);
    assert(rs3_snapshot_action_bar(test_fixture->snapshot, output, RS3_MAX_ACTION_BAR_SLOTS,
                                   &required) == RS3_OK);
    output[FIRST_ADDITIONAL_SLOT].key_code = 255;
    assert(test_fixture->snapshot->action_bar[FIRST_ADDITIONAL_SLOT].key_code == 1);
    rs3_interface_info info;
    assert(rs3_snapshot_interface_info(test_fixture->snapshot, &info, sizeof info - 1) ==
           RS3_E_ABI);
    assert(rs3_interface_sizeof(1) == sizeof info);
    assert(rs3_interface_sizeof(2) == sizeof(rs3_interface_observation));
    assert(rs3_interface_sizeof(3) == sizeof output[0]);
    assert(rs3_interface_sizeof(0) == 0);
    fixture_destroy(test_fixture);
}

static fixture *december_bank_fixture(const client_profile *profile)
{
    fixture *sample = bank_fixture();
    sample->context->target.profile = profile;
    rs3_interface_observation *bank = &sample->snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_UNSUPPORTED_PROFILE);
    static const unsigned char thunk[] = {0x48, 0x83, 0xc1, 0x28, 0xe9, 0xc7, 0xf6, 0x8a, 0};
    static const unsigned char getter[] = {0x48, 0x83, 0xec, 0x28, 0x83, 0xfa, 0xff, 0x7e,
                                           0x24, 0x4c, 0x8b, 0x41, 0x18, 0x48, 0x8b, 0x41,
                                           0x20, 0x49, 0x2b, 0xc0, 0x48, 0xc1, 0xf8, 0x04,
                                           0x3b, 0xd0, 0x7d, 0x11, 0x48, 0x63, 0xc2, 0x48};
    const uint32_t addresses[] = {0x3c8b10, 0xc781e0, 0x3cb4c9, 0x3cb527};
    const size_t sizes[] = {sizeof thunk, sizeof getter, 14, 3};
    const unsigned char *code[] = {thunk, getter,
                                   fixture_bytes(sample, FIXTURE_MODULE_BASE + 0x3ca949, 14),
                                   fixture_bytes(sample, FIXTURE_MODULE_BASE + 0x3ca9a7, 3)};
    for (unsigned index = 0; index < 4; index++)
    {
        uint64_t address = FIXTURE_MODULE_BASE + addresses[index];
        fixture_add_block(sample, address, sizes[index]);
        memcpy(fixture_bytes(sample, address, sizes[index]), code[index], sizes[index]);
    }
    fixture_put_u64(sample, UI_MANAGER, FIXTURE_MODULE_BASE + 0x1518978);
    fixture_put_u64(sample, UI_MANAGER + 0x10, FIXTURE_MODULE_BASE + 0x1518998);
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_UNMAPPED);
    const uint32_t bank_key = (1477u << 16) | 728u;
    fixture_put_u64(sample, UI_BUCKETS + (UI_BANK_KEY % 3) * 8, 0);
    fixture_put_u64(sample, UI_BUCKETS + (bank_key % 3) * 8, UI_NODE);
    fixture_put_u32(sample, UI_NODE, bank_key);
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == 1 && bank->interface_id == 517);
    assert(sample->snapshot->interfaces[RS3_UI_ENRAGE - 1].open == -1);
    sample->snapshot->info.status = RS3_AVAILABLE;
    return sample;
}

static void check_december_bank(const client_profile *profile)
{
    fixture *sample = december_bank_fixture(profile);
    const uint32_t bank_key = (1477u << 16) | 728u;
    const rs3_interface_observation *bank = &sample->snapshot->interfaces[RS3_UI_BANK_PRESET - 1];
    assert(rs3_snapshot_lodestone_open(sample->snapshot) == 0);
    const uint32_t network_key = (1477u << 16) | 772u;
    fixture_put_u64(sample, UI_BUCKETS + (bank_key % 3) * 8, 0);
    fixture_put_u64(sample, UI_BUCKETS + (network_key % 3) * 8, UI_NODE);
    fixture_put_u32(sample, UI_NODE, network_key);
    fixture_put_u32(sample, UI_VALUE + 12, 1092);
    fixture_put_u64(sample, UI_CACHE + 1092 * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(sample, UI_RECORDS + 0x200, 1092);
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_lodestone_open(sample->snapshot) == 1 && bank->open == 0);
    fixture_put_u32(sample, UI_NODE, network_key + 3);
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_lodestone_open(sample->snapshot) == -1);
    assert(rs3_snapshot_lodestone_open(NULL) == -1);
    fixture_put_u64(sample, UI_MANAGER + 0x10, FIXTURE_MODULE_BASE + 0x15382e8);
    interface_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(bank->open == -1 && bank->reason == RS3_UI_READ_FAILED);
    fixture_destroy(sample);
}

static void december_bank_checks_its_own_layout(void)
{
    check_december_bank(&profile_6b17ed95);
    check_december_bank(&profile_6b1bd447);
}

static void december_fishing_requires_exact_attached_message(void)
{
    static const char message[] = "You can't carry any more fish.";
    const uint32_t bank_key = (1477u << 16) | 728u;
    const uint32_t message_key = (1477u << 16) | 796u;
    const uint32_t dialog = 1186;
    const uint32_t component = 3;
    const uint64_t message_bucket = UI_BUCKETS + (message_key % 3) * 8;
    fixture *sample = december_bank_fixture(&profile_6b17ed95);
    rs3_snapshot *snapshot = sample->snapshot;
    assert(rs3_snapshot_fishing_full_message(NULL) == -1);
    assert(rs3_snapshot_fishing_full_message(snapshot) == 0);
    fixture_put_u64(sample, UI_BUCKETS + (bank_key % 3) * 8, 0);
    fixture_put_u64(sample, message_bucket, UI_NODE);
    fixture_put_u32(sample, UI_NODE, message_key);
    fixture_put_u32(sample, UI_VALUE + 12, dialog);
    fixture_add_block(sample, UI_COMPONENTS, 9 * 24);
    fixture_add_block(sample, UI_HEADING, 0x1a8);
    fixture_add_block(sample, UI_TEXT_HEAP, sizeof message);
    fixture_put_u64(sample, UI_CACHE + dialog * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(sample, UI_RECORDS + 0x200, dialog);
    fixture_put_u64(sample, UI_RECORDS + 0x208, UI_COMPONENTS);
    fixture_put_u64(sample, UI_RECORDS + 0x210, UI_COMPONENTS + 9 * 24);
    fixture_put_u64(sample, UI_COMPONENTS + component * 24 + 16, UI_HEADING);
    fixture_put_u64(sample, UI_HEADING, FIXTURE_MODULE_BASE + 0x1510c28);
    fixture_put_u32(sample, UI_HEADING + 0x18, component << 16 | dialog);
    fixture_put_u64(sample, UI_HEADING + 0x190, UI_TEXT_HEAP);
    fixture_put_u64(sample, UI_HEADING + 0x198, sizeof message - 1);
    fixture_put_u64(sample, UI_HEADING + 0x1a0, 0x8000000000000020ull);
    memcpy(fixture_bytes(sample, UI_TEXT_HEAP, sizeof message), message, sizeof message);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_fishing_full_message(snapshot) == 1);

    /* A torn read, a different string and a different parent must never permit Escape. */
    fixture_mutate_on_read(sample, UI_TEXT_HEAP, 2, UI_TEXT_HEAP, 0x41414141);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_fishing_full_message(snapshot) == -1);
    fixture_clear_mutation(sample);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_fishing_full_message(snapshot) == -1);
    memcpy(fixture_bytes(sample, UI_TEXT_HEAP, sizeof message), message, sizeof message);
    fixture_put_u32(sample, UI_NODE, message_key + 3);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_fishing_full_message(snapshot) == -1);

    /* Removing the attachment leaves the exact message cached. */
    fixture_put_u64(sample, message_bucket, 0);
    fixture_put_u64(sample, UI_MANAGER + 0x128, 0);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_fishing_full_message(snapshot) == 0);
    interface_clear(snapshot);
    assert(rs3_snapshot_fishing_full_message(snapshot) == -1);
    fixture_destroy(sample);
}

static void december_tutorial_checks_prompt_and_label(void)
{
    static const char message[] =
        "This tutorial will show you basic controls, and how to get started in the world.<br>"
        "If you are new to RuneScape, we recommend you complete it.<br><br>"
        "Are you sure you want to skip it?";
    static const char reward[] = "You have completed Learning the Ropes!";
    const uint32_t bank_key = (1477u << 16) | 728u;
    const uint32_t prompt_key = (1477u << 16) | 781u;
    const uint32_t reward_key = (1477u << 16) | 772u;
    const uint64_t body = UI_HEADING + 0x200;
    const uint64_t text_class = FIXTURE_MODULE_BASE + 0x1510c28;
    fixture *sample = december_bank_fixture(&profile_6b17ed95);
    rs3_snapshot *snapshot = sample->snapshot;
    assert(rs3_snapshot_tutorial_dialog(NULL) == -1);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == RS3_TUTORIAL_NONE);
    fixture_put_u64(sample, UI_BUCKETS + (bank_key % 3) * 8, 0);
    fixture_put_u64(sample, UI_BUCKETS + (prompt_key % 3) * 8, UI_NODE);
    fixture_put_u32(sample, UI_NODE, prompt_key);
    fixture_put_u32(sample, UI_VALUE + 12, 847);
    fixture_add_block(sample, UI_COMPONENTS, 27 * 24);
    fixture_add_block(sample, UI_HEADING, 0x400);
    fixture_add_block(sample, UI_TEXT_HEAP, sizeof message);
    fixture_put_u64(sample, UI_CACHE + 847 * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(sample, UI_RECORDS + 0x200, 847);
    fixture_put_u64(sample, UI_RECORDS + 0x208, UI_COMPONENTS);
    fixture_put_u64(sample, UI_RECORDS + 0x210, UI_COMPONENTS + 27 * 24);
    fixture_put_u64(sample, UI_COMPONENTS + 26 * 24 + 16, UI_HEADING);
    fixture_put_u64(sample, UI_HEADING, text_class);
    fixture_put_u32(sample, UI_HEADING + 0x18, 26u << 16 | 847u);
    fixture_put_u64(sample, UI_COMPONENTS + 8 * 24 + 16, body);
    fixture_put_u64(sample, body, text_class);
    fixture_put_u32(sample, body + 0x18, 8u << 16 | 847u);
    fixture_put_u64(sample, body + 0x190, UI_TEXT_HEAP);
    fixture_put_u64(sample, body + 0x198, sizeof message - 1);
    fixture_put_u64(sample, body + 0x1a0, 0x8000000000000000ull | (sizeof message - 1));
    memcpy(fixture_bytes(sample, UI_TEXT_HEAP, sizeof message), message, sizeof message);
    set_heading(sample, "No");
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);
    set_heading(sample, "Yes");
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == RS3_TUTORIAL_CONFIRM);
    fixture_mutate_on_read(sample, UI_TEXT_HEAP, 2, UI_TEXT_HEAP, 0x41414141);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);
    fixture_clear_mutation(sample);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);

    fixture_put_u64(sample, UI_BUCKETS + (prompt_key % 3) * 8, 0);
    fixture_put_u64(sample, UI_BUCKETS + (reward_key % 3) * 8, UI_NODE);
    fixture_put_u32(sample, UI_NODE, reward_key);
    fixture_put_u32(sample, UI_VALUE + 12, 1244);
    fixture_put_u64(sample, UI_CACHE + 1244 * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(sample, UI_RECORDS + 0x200, 1244);
    fixture_put_u64(sample, UI_COMPONENTS + 25 * 24 + 16, body);
    fixture_put_u32(sample, body + 0x18, 25u << 16 | 1244u);
    fixture_put_u64(sample, body + 0x198, sizeof reward - 1);
    memcpy(fixture_bytes(sample, UI_TEXT_HEAP, sizeof reward), reward, sizeof reward);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == RS3_TUTORIAL_REWARD);
    fixture_put_u32(sample, UI_NODE, reward_key + 3);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);
    interface_clear(snapshot);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);
    fixture_destroy(sample);
}

static void december_guide_dialog_requires_attached_speaker(void)
{
    static const char speaker[] = "Reginald the Gielinor Guide";
    const uint32_t bank_key = (1477u << 16) | 728u;
    const uint32_t dialog_key = (1477u << 16) | 796u;
    const uint32_t dialog = 1184;
    const uint32_t component = 4;
    const uint64_t bucket = UI_BUCKETS + (dialog_key % 3) * 8;
    fixture *sample = december_bank_fixture(&profile_6b17ed95);
    rs3_snapshot *snapshot = sample->snapshot;
    fixture_put_u64(sample, UI_BUCKETS + (bank_key % 3) * 8, 0);
    fixture_put_u64(sample, bucket, UI_NODE);
    fixture_put_u32(sample, UI_NODE, dialog_key);
    fixture_put_u32(sample, UI_VALUE + 12, dialog);
    fixture_add_block(sample, UI_COMPONENTS, 5 * 24);
    fixture_add_block(sample, UI_HEADING, 0x1a8);
    fixture_add_block(sample, UI_TEXT_HEAP, sizeof speaker);
    fixture_put_u64(sample, UI_CACHE + dialog * 16 + 8, UI_RECORDS + 0x200);
    fixture_put_u32(sample, UI_RECORDS + 0x200, dialog);
    fixture_put_u64(sample, UI_RECORDS + 0x208, UI_COMPONENTS);
    fixture_put_u64(sample, UI_RECORDS + 0x210, UI_COMPONENTS + 5 * 24);
    fixture_put_u64(sample, UI_COMPONENTS + component * 24 + 16, UI_HEADING);
    fixture_put_u64(sample, UI_HEADING, FIXTURE_MODULE_BASE + 0x1510c28);
    fixture_put_u32(sample, UI_HEADING + 0x18, component << 16 | dialog);
    set_heading(sample, "Banker");
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == -1);
    fixture_put_u64(sample, UI_HEADING + 0x190, UI_TEXT_HEAP);
    fixture_put_u64(sample, UI_HEADING + 0x198, sizeof speaker - 1);
    fixture_put_u64(sample, UI_HEADING + 0x1a0, 0x8000000000000020ull);
    memcpy(fixture_bytes(sample, UI_TEXT_HEAP, sizeof speaker), speaker, sizeof speaker);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == RS3_TUTORIAL_GUIDE);
    assert(rs3_snapshot_fishing_full_message(snapshot) == -1);
    fixture_put_u64(sample, bucket, 0);
    fixture_put_u64(sample, UI_MANAGER + 0x128, 0);
    interface_stage(sample->context, snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    assert(rs3_snapshot_tutorial_dialog(snapshot) == RS3_TUTORIAL_NONE);
    fixture_destroy(sample);
}

int main(void)
{
    RUN_TEST(december_guide_dialog_requires_attached_speaker);
    RUN_TEST(december_tutorial_checks_prompt_and_label);
    RUN_TEST(december_fishing_requires_exact_attached_message);
    RUN_TEST(december_bank_checks_its_own_layout);
    RUN_TEST(four_curse_bindings);
    RUN_TEST(items_moves_and_preset_switches);
    RUN_TEST(changing_domains_clear_only_their_own_validity);
    RUN_TEST(unsupported_codes_remain_raw);
    RUN_TEST(oversized_packed_values_are_rejected);
    RUN_TEST(ui_unknown_and_frame_reset);
    RUN_TEST(caller_owned_copy_contract);
    RUN_TEST(bank_attachment_is_distinct_from_cached_presence);
    RUN_TEST(bank_rejects_torn_cycles_and_reused_manager);
    RUN_TEST(bank_requires_guards_root_and_bounded_complete_graph);
    RUN_TEST(enrage_requires_heading_not_just_generic_dialog_id);
    RUN_TEST(enrage_rejects_torn_and_oversized_heading);
    RUN_TEST(ui_rejects_duplicate_keys_and_changing_vtable);
    return 0;
}
