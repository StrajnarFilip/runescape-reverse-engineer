/* Effect observations must never infer safety from missing or torn candidates. */
#include "fixture.h"

#include <string.h>

#include "effects.h"

#define EFFECT_NODES    0xb00000ull
#define DEVOTION_EXPIRY 3901u

static void unknown_is_not_absent(void)
{
    fixture *test_fixture = fixture_create();
    assert(fixture_decode(test_fixture));
    const rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(snapshot->effects_info.count == RS3_EFFECT_COUNT);
    assert(snapshot->effects_info.complete == 0);
    for (unsigned index = 0; index < RS3_EFFECT_COUNT; index++)
    {
        const rs3_effect *effect = &snapshot->effects[index];
        assert(effect->effect_id == index + 1);
        assert(effect->flags == 0 && effect->active == -1);
        assert(effect->stacks == -1 && effect->remaining_ms == -1);
    }
    assert(snapshot->effects[RS3_EFFECT_ANIMA_VIRUS - 1].reason == RS3_EFFECT_UNMAPPED);
    assert(snapshot->effects[RS3_EFFECT_DEVOTION - 1].reason == RS3_EFFECT_NOT_SET);
    fixture_destroy(test_fixture);
}

static void raw_changes_are_not_buff_proof(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, DEVOTION_EXPIRY, 1300);
    assert(fixture_decode(test_fixture));
    rs3_effect *effect = &test_fixture->snapshot->effects[RS3_EFFECT_DEVOTION - 1];
    assert(effect->raw_valid_mask == 1 && effect->raw_expiry == 1300);
    assert(effect->reason == RS3_EFFECT_UNVALIDATED);
    assert(effect->flags == 0 && effect->remaining_ms == -1);
    /* Zero is an observed candidate, not validated buff absence. */
    fixture_put_u32(test_fixture, EFFECT_NODES + 8, 0);
    assert(fixture_decode(test_fixture));
    assert(effect->raw_valid_mask == 1 && effect->raw_expiry == 0);
    assert(effect->active == -1);
    fixture_destroy(test_fixture);
}

static void torn_values_invalidate_the_observation(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, DEVOTION_EXPIRY, 1300);
    fixture_mutate_on_read(test_fixture, EFFECT_NODES, 2, EFFECT_NODES + 8, 1400);
    effects_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    const rs3_effect *effect = &test_fixture->snapshot->effects[RS3_EFFECT_DEVOTION - 1];
    assert(effect->raw_valid_mask == 0 && effect->reason == RS3_EFFECT_READ_FAILED);
    fixture_destroy(test_fixture);
}

static void special_effect_timers_preserve_unknown_presence(void)
{
    fixture *test_fixture = fixture_create();
    const uint64_t second_node = EFFECT_NODES + 0x100;
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_add_block(test_fixture, second_node, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, 8301,
                         FIXTURE_LOGIC_TICK + 100);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, second_node, 7092,
                         FIXTURE_LOGIC_TICK + 200);
    assert(fixture_decode(test_fixture));
    const rs3_effect *weapon =
        &test_fixture->snapshot->effects[RS3_EFFECT_IGNEOUS_SHOWDOWN_COOLDOWN - 1];
    const rs3_effect *stored = &test_fixture->snapshot->effects[RS3_EFFECT_DRAGON_SCIMITAR - 1];
    assert(weapon->expiry_var == 8301 && weapon->raw_expiry == FIXTURE_LOGIC_TICK + 100);
    assert(stored->expiry_var == 7092 && stored->raw_expiry == FIXTURE_LOGIC_TICK + 200);
    assert(weapon->raw_valid_mask == 1 && stored->raw_valid_mask == 1);
    assert(weapon->reason == RS3_EFFECT_PRESENCE_UNMAPPED);
    assert(stored->reason == RS3_EFFECT_PRESENCE_UNMAPPED);
    assert(weapon->flags == RS3_EFFECT_REMAINING_KNOWN);
    assert(stored->flags == RS3_EFFECT_REMAINING_KNOWN);
    assert(weapon->remaining_ms == 2000 && stored->remaining_ms == 4000);
    assert(weapon->active == -1 && stored->active == -1);
    /* Existing IDs and ABI record sizes remain stable; old small buffers negotiate capacity. */
    rs3_effect output[14];
    memset(output, 0x5a, sizeof output);
    uint32_t required = 0;
    assert(rs3_snapshot_effects(test_fixture->snapshot, output, 14, &required) == RS3_E_BUFFER);
    assert(required == 16 && output[0].effect_id == 0x5a5a5a5a);
    fixture_destroy(test_fixture);
}

static void special_deadlines_reject_outliers_and_do_not_calibrate_other_profiles(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, 8301,
                         FIXTURE_LOGIC_TICK + 3001);
    assert(fixture_decode(test_fixture));
    const rs3_effect *effect =
        &test_fixture->snapshot->effects[RS3_EFFECT_IGNEOUS_SHOWDOWN_COOLDOWN - 1];
    assert(effect->raw_valid_mask == 1 && effect->flags == 0 && effect->remaining_ms == -1);
    fixture_put_u32(test_fixture, EFFECT_NODES + 8, FIXTURE_LOGIC_TICK - 1);
    assert(fixture_decode(test_fixture));
    assert(effect->remaining_ms == 0 && effect->flags == RS3_EFFECT_REMAINING_KNOWN);
    assert(effect->active == -1);
    fixture_destroy(test_fixture);

    test_fixture = fixture_create_for_profile(&profile_compatibility);
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, 7092,
                         FIXTURE_LOGIC_TICK + 100);
    effects_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    effect = &test_fixture->snapshot->effects[RS3_EFFECT_DRAGON_SCIMITAR - 1];
    assert(effect->raw_valid_mask == 1 && effect->reason == RS3_EFFECT_UNVALIDATED);
    assert(effect->flags == 0 && effect->remaining_ms == -1);
    fixture_destroy(test_fixture);
}

static void profile_and_frame_invalidation(void)
{
    fixture *test_fixture = fixture_create_for_profile(&profile_compatibility);
    effects_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_CLIENT);
    /* Compatibility Mode reads the same variable candidates; this fixture has no tables. */
    assert(test_fixture->snapshot->effects_info.reason != RS3_EFFECT_UNSUPPORTED_PROFILE);
    assert(test_fixture->snapshot->effects[RS3_EFFECT_DEVOTION - 1].reason !=
           RS3_EFFECT_UNSUPPORTED_PROFILE);
    effects_clear(test_fixture->snapshot);
    assert(test_fixture->snapshot->effects_info.count == 0);
    assert(test_fixture->snapshot->effects_info.status == RS3_UNAVAILABLE);
    assert(test_fixture->snapshot->effects[RS3_EFFECT_DEVOTION - 1].raw_valid_mask == 0);
    fixture_destroy(test_fixture);
}

static void acquisition_updates_do_not_inherit_effect_units(void)
{
    const client_profile *profiles[] = {&profile_updated, &profile_952_4, &profile_952_5};
    const uint32_t variables[] = {3732u, 8301u, 7092u};
    const uint32_t effect_ids[] = {RS3_EFFECT_OVERLOAD, RS3_EFFECT_IGNEOUS_SHOWDOWN_COOLDOWN,
                                   RS3_EFFECT_DRAGON_SCIMITAR};
    for (unsigned profile_index = 0; profile_index < sizeof profiles / sizeof profiles[0];
         profile_index++)
    {
        fixture *test_fixture = fixture_create_for_profile(profiles[profile_index]);
        for (unsigned index = 0; index < sizeof variables / sizeof variables[0]; index++)
        {
            uint64_t node = EFFECT_NODES + index * 0x100u;
            fixture_add_block(test_fixture, node, FIXTURE_VARIABLE_NODE_BYTES);
            fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, node, variables[index],
                                 FIXTURE_LOGIC_TICK + 100u);
        }
        assert(fixture_decode(test_fixture));
        for (unsigned index = 0; index < sizeof effect_ids / sizeof effect_ids[0]; index++)
        {
            const rs3_effect *effect = &test_fixture->snapshot->effects[effect_ids[index] - 1];
            assert(effect->raw_valid_mask == 1);
            assert(effect->raw_expiry == FIXTURE_LOGIC_TICK + 100u);
            assert(effect->reason == RS3_EFFECT_UNVALIDATED);
            assert(effect->flags == 0 && effect->remaining_ms == -1 && effect->active == -1);
        }
        fixture_destroy(test_fixture);
    }
}

static void expiry_does_not_prove_presence(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, EFFECT_NODES, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_CLIENT_TABLE, EFFECT_NODES, 3732,
                         FIXTURE_LOGIC_TICK + 50);
    assert(fixture_decode(test_fixture));
    const rs3_effect *effect = &test_fixture->snapshot->effects[RS3_EFFECT_OVERLOAD - 1];
    assert(effect->remaining_ms == 1000 && effect->flags == RS3_EFFECT_REMAINING_KNOWN);
    assert(effect->active == -1 && effect->stacks == -1);
    assert(effect->reason == RS3_EFFECT_PRESENCE_UNMAPPED);
    fixture_put_u32(test_fixture, EFFECT_NODES + 8, FIXTURE_LOGIC_TICK - 1);
    assert(fixture_decode(test_fixture));
    assert(effect->remaining_ms == 0 && effect->active == -1);
    /* Reject a future endpoint outside the bounded clock interval. */
    fixture_put_u32(test_fixture, EFFECT_NODES + 8, FIXTURE_LOGIC_TICK + 180001);
    assert(fixture_decode(test_fixture));
    assert(effect->remaining_ms == -1 && effect->flags == 0);
    fixture_destroy(test_fixture);
}

static void caller_owned_accessors(void)
{
    fixture *test_fixture = fixture_create();
    assert(fixture_decode(test_fixture));
    rs3_effect output[RS3_EFFECT_COUNT];
    memset(output, 0x5a, sizeof output);
    uint32_t required = 0;
    assert(rs3_snapshot_effects(test_fixture->snapshot, output, 1, &required) == RS3_E_BUFFER);
    assert(required == RS3_EFFECT_COUNT && output[0].effect_id == 0x5a5a5a5a);
    assert(rs3_snapshot_effects(test_fixture->snapshot, output, RS3_EFFECT_COUNT, &required) ==
           RS3_OK);
    assert(output[0].effect_id == RS3_EFFECT_BERSERK);
    output[0].effect_id = 999;
    assert(test_fixture->snapshot->effects[0].effect_id == RS3_EFFECT_BERSERK);
    rs3_effects_info info;
    assert(rs3_snapshot_effects_info(test_fixture->snapshot, &info, sizeof info - 1) == RS3_E_ABI);
    assert(rs3_snapshot_effects(NULL, output, RS3_EFFECT_COUNT, &required) == RS3_E_ARGUMENT);
    assert(rs3_effects_sizeof(1) == sizeof info);
    assert(rs3_effects_sizeof(2) == sizeof output[0]);
    assert(rs3_effects_sizeof(999) == 0);
    fixture_destroy(test_fixture);
}

int main(void)
{
    RUN_TEST(unknown_is_not_absent);
    RUN_TEST(raw_changes_are_not_buff_proof);
    RUN_TEST(torn_values_invalidate_the_observation);
    RUN_TEST(special_effect_timers_preserve_unknown_presence);
    RUN_TEST(special_deadlines_reject_outliers_and_do_not_calibrate_other_profiles);
    RUN_TEST(profile_and_frame_invalidation);
    RUN_TEST(acquisition_updates_do_not_inherit_effect_units);
    RUN_TEST(expiry_does_not_prove_presence);
    RUN_TEST(caller_owned_accessors);
    return 0;
}
