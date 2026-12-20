/* Player variables, sparse tables, profile selection and registry validation. */
#include "fixture.h"

#include <string.h>

#include "player.h"
#include "process.h"
#include "variables.h"

static void decodes_player_values_and_sparse_variables(void)
{
    fixture *test_fixture = fixture_create();
    rs3_player *player = &test_fixture->snapshot->player;
    assert(fixture_decode(test_fixture));
    assert(player->raw_variables[RS3_HEALTH] == 8700);
    assert(player->raw_variables[RS3_PRAYER_PACKED] == 7635);
    assert(player->gcd_remaining_ms == 1700);
    assert(player->valid_variables == (1u << RS3_VARIABLE_COUNT) - 1);

    /* A sparse UINTPTR_MAX sentinel is not followed or interpreted as zero. */
    uint64_t adrenaline_bucket =
        FIXTURE_PLAYER_TABLE + (profile_variable_ids[RS3_ADRENALINE] % FIXTURE_BUCKET_COUNT) * 8;
    fixture_put_u64(test_fixture, adrenaline_bucket, FIXTURE_SENTINEL);
    assert(fixture_decode(test_fixture));
    assert(!(player->valid_variables & (1u << RS3_ADRENALINE)));

    /* Numeric int64 variants are supported, including their sign. */
    uint64_t health_node = FIXTURE_VARIABLE_NODES + RS3_HEALTH * FIXTURE_VARIABLE_NODE_BYTES;
    fixture_put_u64(test_fixture, health_node + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, (uint64_t)-1);
    *fixture_bytes(test_fixture, health_node + LAYOUT_VARIABLE_NODE_TYPE_OFFSET, 1) =
        VARIABLE_TYPE_INT64;
    variable_table table = {FIXTURE_PLAYER_TABLE, FIXTURE_BUCKET_COUNT, FIXTURE_SENTINEL};
    int64_t value = 0;
    int present = 0;
    assert(variable_table_find(test_fixture->context, &table, profile_variable_ids[RS3_HEALTH],
                               &value, &present));
    assert(present && value == -1);
    fixture_destroy(test_fixture);
}

static void rejects_unknown_profiles_cycles_and_mismatched_contexts(void)
{
    fixture *test_fixture = fixture_create();
    rs3_context *context = test_fixture->context;
    uint64_t read_calls_before = context->read_call_count;
    assert(!process_select_profile(context, "bad hash"));
    assert(context->read_call_count == read_calls_before);

    /* A node that links to itself is a cycle, not an endless chain. */
    uint64_t health_node = FIXTURE_VARIABLE_NODES + RS3_HEALTH * FIXTURE_VARIABLE_NODE_BYTES;
    fixture_put_u32(test_fixture, health_node + LAYOUT_VARIABLE_NODE_KEY_OFFSET, 999);
    fixture_put_u64(test_fixture, health_node + LAYOUT_VARIABLE_NODE_NEXT_OFFSET, health_node);
    variable_table table = {FIXTURE_PLAYER_TABLE, FIXTURE_BUCKET_COUNT, FIXTURE_SENTINEL};
    int64_t value;
    int present;
    assert(
        !variable_table_find(context, &table, profile_variable_ids[RS3_HEALTH], &value, &present));
    assert(strstr(context->failure_message, "cycle") != NULL);
    fixture_destroy(test_fixture);

    /* An NPC whose bucket chain loops without its ID is skipped, not fatal. */
    test_fixture = fixture_create();
    fixture_put_u32(test_fixture, FIXTURE_NPC_NODE, FIXTURE_NPC_RUNTIME_ID + 1);
    fixture_put_u64(test_fixture, FIXTURE_NPC_NODE + 24, FIXTURE_NPC_NODE);
    assert(fixture_decode(test_fixture));
    assert(test_fixture->snapshot->info.skipped_npcs == 1);
    assert(test_fixture->snapshot->info.npc_count == 0);

    /* A client context with the wrong virtual table is an unsupported client. */
    fixture_put_u64(test_fixture, FIXTURE_CLIENT, FIXTURE_MODULE_BASE);
    assert(!fixture_decode(test_fixture));
    assert(test_fixture->context->failure_reason == RS3_UNSUPPORTED_CLIENT);
    fixture_destroy(test_fixture);
}

static void optional_divination_base_level(void)
{
    fixture *sample = fixture_create();
    uint64_t base =
        FIXTURE_SKILL_ENTRIES + 25 * LAYOUT_SKILL_STRIDE + LAYOUT_SKILL_BASE_LEVEL_OFFSET;
    assert(rs3_snapshot_divination_base_level(NULL) == 0);
    fixture_put_u32(sample, base + 4, 97);
    for (uint32_t level = 0; level <= 100; level++)
    {
        fixture_put_u32(sample, base, level);
        assert(fixture_decode(sample));
        assert(rs3_snapshot_divination_base_level(sample->snapshot) ==
               (level <= 99 ? (int32_t)level : 0));
    }
    fixture_destroy(sample);
}

static void optional_fishing_base_level(void)
{
    const uint32_t fishing_index = 10;
    fixture *sample = fixture_create();
    uint64_t base = FIXTURE_SKILL_ENTRIES + fishing_index * LAYOUT_SKILL_STRIDE +
                    LAYOUT_SKILL_BASE_LEVEL_OFFSET;
    assert(rs3_snapshot_fishing_base_level(NULL) == 0);
    fixture_put_u32(sample, base + sizeof(int32_t), 91);
    for (uint32_t level = 0; level <= 100; level++)
    {
        fixture_put_u32(sample, base, level);
        assert(fixture_decode(sample));
        assert(rs3_snapshot_fishing_base_level(sample->snapshot) ==
               (level <= 99 ? (int32_t)level : 0));
        assert(rs3_snapshot_divination_base_level(sample->snapshot) == 54);
    }
    fixture_destroy(sample);
}

static void check_revolution_settings(const client_profile *profile)
{
    fixture *sample = fixture_create_for_profile(profile);
    uint64_t mode = FIXTURE_EXTRA_VARIABLES;
    uint64_t automatic = mode + FIXTURE_VARIABLE_NODE_BYTES;
    sample->snapshot->info.status = RS3_AVAILABLE;
    assert(rs3_snapshot_revolution(NULL) == -1);
    assert(
        player_read_variables(sample->context, FIXTURE_PLAYER, FIXTURE_CLIENT, sample->snapshot));
    assert(rs3_snapshot_revolution(sample->snapshot) == -1);
    fixture_add_block(sample, mode, 2 * FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(sample, FIXTURE_PLAYER_TABLE, mode, 13849, 1);
    fixture_put_variable(sample, FIXTURE_PLAYER_TABLE, automatic, 13846, 1);
    assert(
        player_read_variables(sample->context, FIXTURE_PLAYER, FIXTURE_CLIENT, sample->snapshot));
    assert(rs3_snapshot_revolution(sample->snapshot) == 0);
    fixture_put_u32(sample, mode + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 2);
    assert(
        player_read_variables(sample->context, FIXTURE_PLAYER, FIXTURE_CLIENT, sample->snapshot));
    assert(rs3_snapshot_revolution(sample->snapshot) == 0);
    fixture_put_u32(sample, automatic + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 0);
    assert(
        player_read_variables(sample->context, FIXTURE_PLAYER, FIXTURE_CLIENT, sample->snapshot));
    assert(rs3_snapshot_revolution(sample->snapshot) == 1);
    fixture_mutate_on_read(sample, mode, 2, mode + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 1);
    assert(
        player_read_variables(sample->context, FIXTURE_PLAYER, FIXTURE_CLIENT, sample->snapshot));
    assert(rs3_snapshot_revolution(sample->snapshot) == -1);
    fixture_destroy(sample);
}

static void revolution_requires_both_observed_settings(void)
{
    check_revolution_settings(&profile_6b17ed95);
    check_revolution_settings(&profile_6b1bd447);
}

static void optional_lodestone_unlocks(void)
{
    const uint32_t lodestone_varp = 3u;
    const uint64_t node = FIXTURE_EXTRA_VARIABLES;
    fixture *sample = fixture_create();
    assert(rs3_snapshot_lodestone_unlocks(NULL) == -1);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == -1);

    fixture_add_block(sample, node, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(sample, FIXTURE_PLAYER_TABLE, node, lodestone_varp, 0);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == 0);

    /* A signed word with unrelated flags set must still decode its tracked bits. */
    const uint64_t value = node + LAYOUT_VARIABLE_NODE_VALUE_OFFSET;
    fixture_put_u32(sample, value, 0x80001005u);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) ==
           (RS3_LODESTONE_BURTHORPE | RS3_LODESTONE_AL_KHARID | RS3_LODESTONE_YANILLE));
    fixture_put_u32(sample, value, 1u << 23);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == RS3_LODESTONE_ASHDALE);
    /* Lodestone object variants use VarPlayer 3 bits 5 (Edgeville) and 7 (Lumbridge). */
    fixture_put_u32(sample, value, 1u << 5);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == RS3_LODESTONE_EDGEVILLE);
    fixture_put_u32(sample, value, 1u << 7);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == RS3_LODESTONE_LUMBRIDGE);

    *fixture_bytes(sample, node + LAYOUT_VARIABLE_NODE_TYPE_OFFSET, 1) = VARIABLE_TYPE_INT64;
    fixture_put_u64(sample, value, UINT64_C(1) << 40);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_unlocks(sample->snapshot) == -1);
    assert(sample->snapshot->player.raw_variables[RS3_HEALTH] == 8700);
    fixture_destroy(sample);
}

static void lodestones_have_independent_validity(void)
{
    fixture *sample = fixture_create();
    const uint32_t variables[] = {3, 2151, 2253, 7040, 8595, 10762, 12735};
    const uint32_t values[] = {UINT32_MAX, 15, 190, 3, 1u << 22, 1u << 6, 51};
    const uint32_t count = sizeof variables / sizeof variables[0];
    const uint32_t all = (1u << 29) - 1;
    assert(!rs3_snapshot_lodestone_known(NULL));
    fixture_add_block(sample, FIXTURE_EXTRA_VARIABLES, count * FIXTURE_VARIABLE_NODE_BYTES);
    for (uint32_t index = 0; index < count; index++)
    {
        uint64_t node = FIXTURE_EXTRA_VARIABLES + index * FIXTURE_VARIABLE_NODE_BYTES;
        fixture_put_variable(sample, FIXTURE_PLAYER_TABLE, node, variables[index], values[index]);
        assert(fixture_decode(sample));
        if (!index)
        {
            assert(rs3_snapshot_lodestone_known(sample->snapshot) & RS3_LODESTONE_PORT_SARIM);
            assert(!(rs3_snapshot_lodestone_known(sample->snapshot) & RS3_LODESTONE_LUNAR_ISLE));
            assert(!(rs3_snapshot_lodestone_unlocks(sample->snapshot) & RS3_LODESTONE_BANDIT_CAMP));
        }
    }
    assert(rs3_snapshot_lodestone_known(sample->snapshot) == all);
    assert((uint32_t)rs3_snapshot_lodestone_unlocks(sample->snapshot) == all);
    const uint64_t value = FIXTURE_EXTRA_VARIABLES + LAYOUT_VARIABLE_NODE_VALUE_OFFSET;
    fixture_put_u32(sample, value + 3 * FIXTURE_VARIABLE_NODE_BYTES, 2);
    fixture_put_u32(sample, value + 6 * FIXTURE_VARIABLE_NODE_BYTES, 48);
    assert(fixture_decode(sample));
    assert(rs3_snapshot_lodestone_known(sample->snapshot) == all);
    assert((uint32_t)rs3_snapshot_lodestone_unlocks(sample->snapshot) ==
           (all & ~(RS3_LODESTONE_WENDLEWICK | RS3_LODESTONE_MENAPHOS)));
    fixture_destroy(sample);
}

int main(void)
{
    RUN_TEST(lodestones_have_independent_validity);
    RUN_TEST(optional_lodestone_unlocks);
    RUN_TEST(revolution_requires_both_observed_settings);
    RUN_TEST(optional_divination_base_level);
    RUN_TEST(optional_fishing_base_level);
    RUN_TEST(decodes_player_values_and_sparse_variables);
    RUN_TEST(rejects_unknown_profiles_cycles_and_mismatched_contexts);
    puts("PASS: player tests");
    return 0;
}
